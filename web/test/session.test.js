import assert from "node:assert/strict";
import { test } from "node:test";

import { cognitoSession, demoSession, openSession, personFrom, SignedOut, storageOfThisTab } from "../src/session.js";

const RAVI = { sub: "id-1", name: "Ravi Kumar", email: "ravi@mail.test", "cognito:groups": ["volunteers"] };
const BELA = { sub: "id-2", name: "Bela", email: "bela@mail.test", "cognito:groups": ["volunteers", "coordinators"] };
const NOBODY = { sub: "id-3", name: "New", email: "new@mail.test" };

const problem = (name, message = name) => Object.assign(new Error(message), { name });

/** Stands in for the library: the same methods and answers, without a network. */
class Library {
  constructor(claims = null) {
    this.claims = claims; // who is signed in
    this.number = 1; // every renewal gives a new token
    this.renewals = 0;
    this.calls = [];
  }
  async fetchAuthSession({ forceRefresh } = {}) {
    if (this.fails) throw this.fails;
    if (!this.claims) return { tokens: undefined };
    if (forceRefresh) {
      this.renewals += 1;
      await new Promise((resolve) => setTimeout(resolve, 5));
      if (this.refuses) return { tokens: undefined }; // Cognito does not know this sign-in any more
      this.number += 1;
    }
    const { claims, number } = this;
    return { tokens: { idToken: { payload: claims, toString: () => `${claims.sub}-token-${number}` } } };
  }
  async signIn({ username, password }) {
    this.calls.push(["signIn", username, password]);
    if (this.claims) throw problem("UserAlreadyAuthenticatedException"); // as the real one does
    if (this.answer instanceof Error) throw this.answer;
    if (this.next) this.claims = this.next;
    return { nextStep: { signInStep: this.answer ?? "DONE" } };
  }
  async confirmSignIn({ challengeResponse }) {
    this.calls.push(["confirmSignIn", challengeResponse]);
    if (this.confirmAnswer instanceof Error) throw this.confirmAnswer;
    this.claims = this.next;
    return { nextStep: { signInStep: "DONE" } };
  }
  async signOut() {
    this.calls.push(["signOut"]);
    this.claims = null;
  }
}

const memory = () => {
  let value = null;
  return { read: () => value, write: (next) => (value = next) };
};

async function opened(claims, remembered = memory()) {
  const library = new Library(claims);
  const session = cognitoSession(library, remembered);
  await session.start();
  return { library, session };
}

/** A server that accepts some tokens. Keeps what it was sent. */
function server(accepts = () => true) {
  const sent = [];
  const request = async (headers) => {
    sent.push(headers.Authorization);
    return { status: accepts(headers.Authorization) ? 200 : 401 };
  };
  return { sent, request };
}

// ------------------------------------------------------------------- token to person ---

test("the token says who it is: the name, or the part of the email before the @, never a whole email", () => {
  assert.equal(personFrom(RAVI).name, "Ravi Kumar");
  assert.equal(personFrom({ ...RAVI, name: undefined }).name, "ravi");
  assert.equal(personFrom({ ...RAVI, name: "ravi@mail.test" }).name, "ravi");
  assert.equal(personFrom({ ...RAVI, name: "  रवि \n कुमार " }).name, "रवि कुमार");
  assert.equal(personFrom({ ...RAVI, name: "R".repeat(200) }).name.length, 60);
  assert.equal(personFrom({ sub: "id" }).name, "Someone");
});

test("the groups in the token are the roles, and only the groups we know", () => {
  assert.deepEqual(personFrom(BELA).roles, ["volunteer", "coordinator"]);
  assert.deepEqual(personFrom({ ...RAVI, "cognito:groups": ["admins", "donors"] }).roles, ["donor"]);
  assert.deepEqual(personFrom(NOBODY).roles, []);
});

// ------------------------------------------------------------------------- the role ---

test("with one role the page opens at once", async () => {
  const { session } = await opened(RAVI);
  assert.equal(session.state().step, "ready");
  assert.equal(session.state().person.role, "volunteer");
});

test("with several roles the person picks one, and this tab remembers it until they sign out", async () => {
  const tab = memory();
  const { session } = await opened(BELA, tab);
  assert.equal(session.state().step, "chooseRole");
  assert.equal(session.state().person.role, null);
  session.pickRole("coordinator");
  assert.equal(session.state().step, "ready");
  assert.equal(session.state().person.role, "coordinator");

  const reloaded = (await opened(BELA, tab)).session;
  assert.equal(reloaded.state().person.role, "coordinator");
  await reloaded.signOut();
  assert.equal((await opened(BELA, tab)).session.state().step, "chooseRole");
});

test("a role that was taken away is not used any more", async () => {
  const { library, session } = await opened(BELA);
  session.pickRole("coordinator");
  library.claims = { ...BELA, "cognito:groups": ["volunteers"] };
  await session.send(server().request);
  assert.equal(session.state().person.role, "volunteer");
});

test("without a role there is no page, and nothing can be sent", async () => {
  const { session } = await opened(NOBODY);
  assert.equal(session.state().step, "noRole");
  const { sent, request } = server();
  await assert.rejects(session.send(request), SignedOut);
  assert.deepEqual(sent, []);
});

test("someone who has just been given a role gets in by opening the page again", async () => {
  const library = new Library(NOBODY);
  const real = library.fetchAuthSession.bind(library);
  library.fetchAuthSession = async (options) => {
    if (options.forceRefresh) library.claims = { ...NOBODY, "cognito:groups": ["volunteers"] };
    return real(options);
  };
  const session = cognitoSession(library, memory());
  await session.start();
  assert.equal(session.state().step, "ready");
});

// --------------------------------------------------------------- the token and renewing it ---

test("every request carries the ID token as it is, without a word in front", async () => {
  const { session } = await opened(RAVI);
  const { sent, request } = server();
  assert.equal((await session.send(request)).status, 200);
  assert.deepEqual(sent, ["id-1-token-1"]);
});

test("the library is asked before every request, so a token it has renewed is used at once", async () => {
  const { library, session } = await opened(RAVI);
  const { sent, request } = server();
  await session.send(request);
  library.number = 2; // the first one was close to its end
  await session.send(request);
  assert.deepEqual(sent, ["id-1-token-1", "id-1-token-2"]);
});

test("after a 401 the token is renewed once and the request is sent again; nobody notices", async () => {
  const { library, session } = await opened(RAVI);
  const before = session.state();
  const { sent, request } = server((token) => token === "id-1-token-2");
  assert.equal((await session.send(request)).status, 200);
  assert.deepEqual(sent, ["id-1-token-1", "id-1-token-2"]);
  assert.equal(library.renewals, 1);
  assert.equal(session.state(), before);
});

test("many requests that are refused at once share one renewal", async () => {
  const { library, session } = await opened(RAVI);
  const { sent, request } = server((token) => token === "id-1-token-2");
  const answers = await Promise.all(Array.from({ length: 5 }, () => session.send(request)));
  assert.deepEqual(answers.map((answer) => answer.status), [200, 200, 200, 200, 200]);
  assert.equal(library.renewals, 1);
  assert.equal(sent.length, 10);
});

test("a request that is refused after another one has renewed the token does not renew it again", async () => {
  const { library, session } = await opened(RAVI);
  let first = true;
  await session.send(async (headers) => {
    if (!first) return { status: 200, with: headers.Authorization };
    first = false;
    library.number = 2; // meanwhile, somebody else got a new one
    return { status: 401 };
  });
  assert.equal(library.renewals, 0);
});

// ---------------------------------------------------------------------- signed out by the server ---

test("a second 401 shows the sign-in screen, and the page stays underneath", async () => {
  const { library, session } = await opened(RAVI);
  const { sent, request } = server(() => false);
  await assert.rejects(session.send(request), SignedOut);
  assert.equal(sent.length, 2);
  assert.equal(library.renewals, 1);
  assert.equal(session.state().step, "signIn");
  assert.equal(session.state().person.name, "Ravi Kumar");
  assert.match(session.state().note, /Your page is still here/);

  await assert.rejects(session.send(request), SignedOut);
  assert.equal(sent.length, 2, "while signed out, nothing is sent");
});

test("a sign-in that Cognito does not know any more leads to the same screen", async () => {
  const { library, session } = await opened(RAVI);
  library.refuses = true;
  const { sent, request } = server(() => false);
  await assert.rejects(session.send(request), SignedOut);
  assert.deepEqual([sent.length, session.state().step], [1, "signIn"]);

  for (const name of ["UserNotFoundException", "TokenRevokedException", "UserUnAuthenticatedException"]) {
    const { library, session } = await opened(RAVI);
    library.fails = problem(name);
    await assert.rejects(session.send(request), SignedOut, name);
    assert.equal(session.state().step, "signIn", name);
  }
});

test("without a connection nobody is signed out", async () => {
  const { library, session } = await opened(RAVI);
  library.fails = problem("NetworkError");
  const { sent, request } = server();
  await assert.rejects(session.send(request), { name: "NetworkError" });
  assert.deepEqual([sent.length, session.state().step], [0, "ready"]);
  library.fails = undefined;
  assert.equal((await session.send(request)).status, 200);
});

test("the same person who signs in again goes on with the same page", async () => {
  const { library, session } = await opened(BELA);
  session.pickRole("coordinator");
  await assert.rejects(session.send(server(() => false).request), SignedOut);
  library.next = BELA;
  await session.signIn("bela@mail.test", "secret");
  assert.equal(session.state().step, "ready");
  assert.deepEqual([session.state().person.id, session.state().person.role], ["id-2", "coordinator"]);
});

test("someone else who signs in is asked for their own role", async () => {
  const { library, session } = await opened(BELA);
  session.pickRole("coordinator");
  await assert.rejects(session.send(server(() => false).request), SignedOut);
  library.next = { ...BELA, sub: "id-4", name: "Cyra" };
  await session.signIn("cyra@mail.test", "secret");
  assert.deepEqual([session.state().step, session.state().person.role], ["chooseRole", null]);
});

test("someone else who signs in gets their own page, and no old request is sent in their name", async () => {
  const { library, session } = await opened(RAVI);
  const { sent, request } = server();
  const old = session.send(async (headers) => {
    sent.push(headers.Authorization);
    await session.signOut();
    library.next = BELA;
    await session.signIn("bela@mail.test", "secret");
    session.pickRole("coordinator");
    return { status: 401 };
  });
  await assert.rejects(old, SignedOut);
  assert.deepEqual(sent, ["id-1-token-1"], "Ravi's request never goes out with Bela's token");
  assert.deepEqual([session.state().step, session.state().person.name], ["ready", "Bela"]);
  await session.send(request);
  assert.equal(sent.at(-1), "id-2-token-1");
});

test("if the tokens are gone, the next request leads to the sign-in screen", async () => {
  const { library, session } = await opened(RAVI);
  library.claims = null; // signed out in another tab
  const { sent, request } = server();
  await assert.rejects(session.send(request), SignedOut);
  assert.deepEqual([sent.length, session.state().step, session.state().person.name], [0, "signIn", "Ravi Kumar"]);
});

test("signing in does not sign out anybody if nobody was in this tab", async () => {
  const { library, session } = await opened(null);
  library.next = RAVI;
  await session.signIn("ravi@mail.test", "secret");
  assert.deepEqual(library.calls.map(([what]) => what), ["signIn"]);
});

test("signing out leaves nothing behind", async () => {
  const { library, session } = await opened(RAVI);
  await session.signOut();
  assert.deepEqual(session.state(), { step: "signIn", person: null, note: "" });
  assert.deepEqual(library.calls, [["signOut"]]);
});

test("an old token that arrives after signing out does not open the page again", async () => {
  // The library may be in the middle of a renewal that fails, and then gives back what it had.
  const { library, session } = await opened(RAVI);
  let arrive;
  const token = { payload: RAVI, toString: () => "old-token" };
  library.fetchAuthSession = () => new Promise((resolve) => (arrive = () => resolve({ tokens: { idToken: token } })));
  const { sent, request } = server();
  const waiting = session.send(request);
  await session.signOut();
  arrive();
  await assert.rejects(waiting, SignedOut);
  assert.deepEqual([session.state().step, session.state().person, sent.length], ["signIn", null, 0]);
});

test("one refused request cannot open the page again for another one that is still waiting", async () => {
  const { library, session } = await opened(RAVI);
  const real = library.fetchAuthSession.bind(library);
  let arrive;
  library.fetchAuthSession = () => new Promise((resolve) => (arrive = () => resolve(real())));
  const { sent, request } = server(() => false);
  const slow = session.send(request);
  library.fetchAuthSession = real;
  await assert.rejects(session.send(request), SignedOut);
  arrive();
  await assert.rejects(slow, SignedOut);
  assert.deepEqual([session.state().step, sent.length], ["signIn", 2]);
});

const soon = () => new Promise((resolve) => setTimeout(resolve, 1));

/** A request whose first answer comes when the test says so. Later ones are answered at once. */
function slowRequest(status) {
  const sent = [];
  let arrive;
  const request = (headers) => {
    sent.push(headers.Authorization);
    return sent.length > 1 ? Promise.resolve({ status }) : new Promise((resolve) => (arrive = () => resolve({ status })));
  };
  return { sent, request, arrive: () => arrive() };
}

test("a refusal that arrives late does not open the page again, and does not ask Cognito", async () => {
  // The API refuses tokens that Cognito still renews, for example a page built for another stack.
  const { library, session } = await opened(RAVI);
  const first = slowRequest(401);
  const slow = session.send(first.request);
  await soon();
  await assert.rejects(session.send(server(() => false).request), SignedOut);
  const [screen, renewals] = [session.state(), library.renewals];
  let drawn = 0;
  session.subscribe(() => (drawn += 1));
  first.arrive(); // its first 401 arrives only now
  await assert.rejects(slow, SignedOut);
  assert.deepEqual([session.state(), drawn], [screen, 0], "nobody signed in, so the screen does not change at all");
  assert.deepEqual([library.renewals, first.sent.length], [renewals, 1]);
});

test("a refusal from before does not sign out the person who has just signed in again", async () => {
  const { library, session } = await opened(RAVI);
  const first = slowRequest(401);
  const slow = session.send(first.request);
  await soon();
  await assert.rejects(session.send(server(() => false).request), SignedOut);
  library.next = RAVI;
  await session.signIn("ravi@mail.test", "secret");
  assert.equal(session.state().step, "ready");
  first.arrive();
  await assert.rejects(slow, SignedOut);
  assert.deepEqual([session.state().step, first.sent.length], ["ready", 1], "Ravi has just signed in");
});

test("an answer that is not a refusal still counts when it arrives late", async () => {
  const { session } = await opened(RAVI);
  const first = slowRequest(200);
  const slow = session.send(first.request);
  await soon();
  await assert.rejects(session.send(server(() => false).request), SignedOut);
  first.arrive();
  assert.equal((await slow).status, 200); // the page underneath may show it: it is the same person's
});

test("a renewal from an earlier visit is not handed to a later one", async () => {
  const { library, session } = await opened(RAVI);
  const real = library.fetchAuthSession.bind(library);
  let finish;
  library.fetchAuthSession = (options) =>
    options?.forceRefresh ? new Promise((resolve) => (finish = () => resolve(real(options)))) : real(options);
  const old = session.send(server(() => false).request); // refused, and its renewal hangs
  await soon();
  await session.signOut();
  library.next = RAVI;
  library.fetchAuthSession = real;
  await session.signIn("ravi@mail.test", "secret");
  const next = `id-1-token-${library.number + 1}`;
  const { sent, request } = server((token) => token === next); // only a new token will do
  const fresh = Promise.race([session.send(request), new Promise((resolve) => setTimeout(resolve, 200, "waits for the old renewal"))]);
  assert.equal((await fresh).status, 200);
  finish();
  await assert.rejects(old, SignedOut);
  assert.equal(sent.length, 2);
});

test("a sign-in that gives no token says so, instead of doing nothing", async () => {
  const { session } = await opened(null);
  await assert.rejects(session.signIn("ravi@mail.test", "secret"), /Something went wrong/);
});

test("if the page opens without a connection, it says so and can try again", async () => {
  const library = new Library(RAVI);
  library.fails = problem("NetworkError");
  const session = cognitoSession(library, memory());
  await session.start();
  assert.equal(session.state().step, "offline");
  library.fails = undefined;
  await session.start();
  assert.equal(session.state().step, "ready");
});

// ------------------------------------------------------------------------------- signing in ---

test("an email is sent in small letters, because the user pool tells Ravi@ and ravi@ apart", async () => {
  const { library, session } = await opened(null);
  assert.equal(session.state().step, "signIn");
  library.next = RAVI;
  await session.signIn(" Ravi@Mail.test ", "Secret Word");
  assert.deepEqual(library.calls.at(-1), ["signIn", "ravi@mail.test", "Secret Word"]);
  assert.equal(session.state().step, "ready");
});

test("an invited person has to choose a new password first", async () => {
  const { library, session } = await opened(null);
  library.answer = "CONFIRM_SIGN_IN_WITH_NEW_PASSWORD_REQUIRED";
  await session.signIn("ravi@mail.test", "from-the-email");
  assert.equal(session.state().step, "newPassword");

  library.confirmAnswer = problem("InvalidPasswordException", "Password did not conform with policy: Password not long enough");
  await assert.rejects(session.setNewPassword("short"), /another password. Password not long enough\./);
  assert.equal(session.state().step, "newPassword", "they can try again at once");

  library.confirmAnswer = undefined;
  library.next = RAVI;
  await session.setNewPassword("long-enough-now");
  assert.equal(session.state().step, "ready");
});

test("whoever takes too long for the new password starts again", async () => {
  const { library, session } = await opened(null);
  library.answer = "CONFIRM_SIGN_IN_WITH_NEW_PASSWORD_REQUIRED";
  await session.signIn("ravi@mail.test", "from-the-email");
  library.confirmAnswer = problem("NotAuthorizedException", "Invalid session for the user, session is expired.");
  await session.setNewPassword("long-enough-now");
  assert.equal(session.state().step, "signIn");
  assert.match(session.state().note, /password from the email/);
});

test("every no is said in words that help", async () => {
  const words = [
    ["NotAuthorizedException", "Incorrect username or password.", /do not fit together/],
    ["UserNotFoundException", "User does not exist.", /do not fit together/], // does not tell who has an account
    ["NotAuthorizedException", "Password attempts exceeded", /wait a few minutes/],
    ["NotAuthorizedException", "Temporary password has expired and must be reset by an administrator.", /new invitation/],
    ["NotAuthorizedException", "User is disabled.", /switched off/],
    ["TooManyRequestsException", "", /very busy/],
    ["NetworkError", "Failed to fetch", /No connection/],
    ["InternalErrorException", "x", /Something went wrong/],
  ];
  for (const [name, message, expected] of words) {
    const { library, session } = await opened(null);
    library.answer = problem(name, message);
    await assert.rejects(session.signIn("a@mail.test", "b"), expected, message);
    assert.equal(session.state().step, "signIn");
  }
  const { library, session } = await opened(null);
  library.answer = "CONFIRM_SIGN_IN_WITH_TOTP_CODE";
  await assert.rejects(session.signIn("a@mail.test", "b"), /a step that this app does not have/);
});

test("the screen is only drawn again when something has changed", async () => {
  const { session } = await opened(RAVI);
  let drawn = 0;
  const stop = session.subscribe(() => (drawn += 1));
  for (let i = 0; i < 5; i++) await session.send(server().request);
  assert.equal(drawn, 0);
  await session.signOut();
  assert.equal(drawn, 1);
  stop();
});

// -------------------------------------------------------------------------- one tab, one person ---

class Store {
  constructor(entries = {}) {
    this.entries = new Map(Object.entries(entries));
  }
  get length() {
    return this.entries.size;
  }
  key = (index) => [...this.entries.keys()][index];
  getItem = (key) => this.entries.get(key) ?? null;
  setItem = (key, value) => void this.entries.set(key, value);
  removeItem = (key) => void this.entries.delete(key);
}

/** One browser: what all its tabs share, and a way to open a tab. */
function browser() {
  const shared = new Store({ "something-else": "x" });
  const channels = [];
  function openTab(kept = new Store()) {
    const channel = { postMessage: (data) => channels.forEach((other) => other !== channel && other.onmessage?.({ data })) };
    channels.push(channel);
    const storage = storageOfThisTab(kept, shared, channel);
    const key = (who, what) => `CognitoIdentityServiceProvider.client.${who}.${what}`;
    return {
      kept,
      // What the library does with the storage when someone signs in, renews, or signs out.
      async signIn(who, secret) {
        await storage.setItem("CognitoIdentityServiceProvider.client.LastAuthUser", who);
        await storage.setItem(key(who, "refreshToken"), secret);
        await storage.setItem(key(who, "idToken"), `id of ${secret}`);
        await storage.removeItem(key(who, "signInDetails"));
      },
      renew: (who, token) => storage.setItem(key(who, "idToken"), token),
      async signOut() {
        const who = await this.who();
        for (const what of ["idToken", "accessToken", "refreshToken", "clockDrift"]) await storage.removeItem(key(who, what));
        await storage.removeItem("CognitoIdentityServiceProvider.client.LastAuthUser");
      },
      who: () => storage.getItem("CognitoIdentityServiceProvider.client.LastAuthUser"),
      async secret() {
        return storage.getItem(key(await this.who(), "refreshToken"));
      },
      reload: () => openTab(kept),
    };
  }
  return { shared, openTab };
}

const people = (...tabs) => Promise.all(tabs.map(async (tab) => (await tab.secret()) && (await tab.who())));

test("each tab keeps its own person, also when it is loaded again", async () => {
  const { openTab } = browser();
  const [one, two, three] = [openTab(), openTab(), openTab()];
  await one.signIn("ravi", "r1");
  await two.signIn("asha", "a1");
  await three.signIn("omar", "o1");
  assert.deepEqual(await people(one, two, three, one.reload()), ["ravi", "asha", "omar", "ravi"]);
});

test("a new tab starts with the last sign-in, and with nothing else", async () => {
  const { openTab } = browser();
  await openTab().signIn("ravi", "r1");
  await openTab().signIn("asha", "a1");
  const fresh = openTab();
  assert.deepEqual(await people(fresh), ["asha"]);
  assert.deepEqual(
    [...fresh.kept.entries.keys()].filter((key) => key.includes("ravi") || key === "something-else"),
    [],
    "it has no copy of anyone else",
  );
});

test("when Asha signs out, Omar stays, even if his window once started as Asha", async () => {
  const { openTab } = browser();
  const ravi = openTab();
  await ravi.signIn("ravi", "r1");
  const asha = openTab(); // starts as Ravi
  await asha.signOut(); // which ends Ravi's sign-in everywhere: it is the same one
  assert.deepEqual(await people(ravi), [null]);
  await ravi.signIn("ravi", "r2");
  await asha.signIn("asha", "a1");
  const omar = openTab(); // starts as Asha
  assert.deepEqual(await people(omar), ["asha"]);
  await omar.signOut();
  await asha.signIn("asha", "a2");
  await omar.signIn("omar", "o1");

  await asha.signOut();
  assert.deepEqual(await people(ravi, asha, omar), ["ravi", null, "omar"]);
});

test("signing out ends that sign-in in every tab, and no other sign-in of the same person", async () => {
  const { openTab } = browser();
  const [other, first] = [openTab(), openTab()];
  await first.signIn("ravi", "r1");
  const copy = openTab(); // the same sign-in
  await other.signIn("ravi", "r0"); // Ravi signs in once more, somewhere else
  await first.renew("ravi", "a newer token"); // renewing does not make it another sign-in
  await first.signOut();
  assert.deepEqual(await people(first, copy, other), [null, null, "ravi"]);
  assert.deepEqual(await people(openTab()), ["ravi"], "a new tab still starts with the sign-in that is left");
});

test("after the last sign-in has signed out, a new tab starts with nobody", async () => {
  const { shared, openTab } = browser();
  const tab = openTab();
  await tab.signIn("ravi", "r1");
  assert.deepEqual(await people(openTab()), ["ravi"]);
  await tab.signOut();
  assert.deepEqual(await people(openTab(), tab.reload()), [null, null]);
  assert.deepEqual([...shared.entries.keys()], ["something-else"], "nothing of it is left in the browser");
});

// ------------------------------------------------------------------------- the demo sign-in ---

test("the demo sign-in sends who you say you are, also in Hindi", async () => {
  const session = demoSession([memory()]);
  session.start();
  assert.equal(session.state().step, "signIn");
  session.signIn({ role: "volunteer", name: " रवि " });
  const headers = await session.send(async (headers) => headers);
  assert.deepEqual(headers, { "X-Demo-User": encodeURIComponent("रवि"), "X-Demo-Role": "volunteer" });
  session.signOut();
  await assert.rejects(session.send(async () => ({})), SignedOut);
});

test("the demo remembers the last person, and a link can say who it is", () => {
  const last = memory();
  last.write({ role: "organiser", name: "Omar" });
  const reloaded = demoSession([memory(), last]);
  reloaded.start();
  assert.equal(reloaded.state().person.name, "Omar");
  const linked = demoSession([memory(), last], "?role=volunteer&name=Ravi");
  linked.start();
  assert.deepEqual([linked.state().person.name, linked.state().person.role], ["Ravi", "volunteer"]);
  const wrong = demoSession([memory()], "?role=boss&name=Ravi");
  wrong.start();
  assert.equal(wrong.state().step, "signIn");
});

// ---------------------------------------------------------------------- which one is in use ---

class Window {
  sessionStorage = new Store();
  constructor(localStorage = new Store(), search = "") {
    this.localStorage = localStorage;
    this.location = { search };
  }
}

test("with a user pool an account is the only way in, and the library is set up for one person per tab", () => {
  const made = [];
  class Recorded {
    constructor(...settings) {
      made.push(settings);
    }
  }
  const page = new Window(new Store(), "?role=coordinator&name=Asha");
  const session = openSession({ userPoolId: "ap-south-1_AbCdEf123", clientId: "client" }, page, Recorded);
  session.start?.call(null).catch(() => {}); // the stand-in cannot answer; only how it was made matters
  assert.equal(session.demo, false);
  const [[options, , syncTabs]] = made;
  assert.deepEqual([options.userPoolId, options.clientId], ["ap-south-1_AbCdEf123", "client"]);
  assert.equal(options.tokenRefreshThreshold, 300, "renew five minutes before the end");
  assert.equal(syncTabs, false, "the library's own sync is for tabs that share one person");
  assert.equal(typeof options.tokenStorage.getItem, "function", "its tokens go where each tab is its own");
});

test("without a user pool it is the demo sign-in, and a link can say who you are", () => {
  const session = openSession({ userPoolId: "", clientId: "" }, new Window(new Store(), "?role=coordinator&name=Asha"));
  session.start();
  assert.equal(session.demo, true);
  assert.equal(session.state().person.name, "Asha");
});
