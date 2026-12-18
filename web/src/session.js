// Who is using this page. This is the only file that knows.
//
// There are two ways in, and both have the same shape. With a user pool in the settings, people sign in
// with their Cognito account, and there is no other way. Without one (on a laptop, with the local API)
// there is the demo sign-in, where you just say who you are.
//
// state() is what the screen shows:
//   step    starting, offline, signIn, newPassword, chooseRole, noRole, or ready
//   person  { id, name, email, roles, role }. If the sign-in runs out, the person stays here while the
//           step goes back to signIn: so the page stays as it is, and waits under the sign-in screen.
//   note    a line for the sign-in screen: why it is there again

import { CognitoAuth, inMemoryStorageAdapter } from "amazon-cognito-identity-js";

import { settings, settingsProblems } from "./settings.js";

export const ROLES = ["volunteer", "coordinator", "organiser", "donor"];

/** Nobody is signed in any more, so a request was not sent, or was refused. */
export class SignedOut extends Error {
  constructor() {
    super("You were signed out, so this was not sent. Please try again.");
  }
}

/** Why someone could not sign in. `message` is written for people. */
export class SignInProblem extends Error {}

function createState(first) {
  let state = first;
  const listeners = new Set();
  return {
    state: () => state,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    set(changes) {
      const next = { ...state, ...changes };
      if (JSON.stringify(next) === JSON.stringify(state)) return; // nobody has to draw the same thing twice
      state = next;
      for (const listener of listeners) listener();
    },
  };
}

// ---------------------------------------------------------------- with a Cognito account ---

/**
 * @param library  CognitoAuth, or a stand-in for it in the tests
 * @param memory   remembers the chosen role of this tab: { read, write }
 */
export function cognitoSession(library, memory) {
  const { state, subscribe, set } = createState({ step: "starting", person: null, note: "" });

  /** The tokens of this tab, or nothing if nobody is signed in. The library renews them shortly before
   *  they run out. Throws without a connection: we do not know then, so nobody is signed out for it. */
  async function tokens({ renew = false } = {}) {
    try {
      return (await library.fetchAuthSession({ forceRefresh: renew })).tokens;
    } catch (problem) {
      if (!SESSION_IS_OVER.includes(problem.name)) throw problem;
    }
  }

  // A visit lasts from one sign-in screen to the next. The number goes up when a visit ends: because the
  // person left, or was signed out. What was asked during an earlier visit must not open the page
  // again, must not close it, and must never be sent in the name of whoever comes next.
  let visit = 0;
  let renewing = null;
  function endOfVisit(changes) {
    visit += 1;
    renewing = null;
    set({ step: "signIn", ...changes });
  }

  /** The ID token for the visit `during` which it was asked for, or null if that visit is over. */
  async function idToken({ renew = false, during = visit } = {}) {
    const token = (await tokens({ renew }))?.idToken;
    if (!token || during !== visit) return null;
    recognise(token.payload);
    return token.toString();
  }

  /** The token says who this is and what they may do. That can change while the page is open. */
  function recognise(claims) {
    const person = personFrom(claims);
    const before = state().person?.id === person.id ? state().person.role : memory.read()?.[person.id];
    const role = person.roles.length === 1 ? person.roles[0] : person.roles.find((role) => role === before) ?? null;
    const step = role ? "ready" : person.roles.length ? "chooseRole" : "noRole";
    set({ step, person: { ...person, role }, note: "" });
  }

  /** The sign-in is over, but not because the person wanted to leave. The page waits underneath. */
  function fallAsleep() {
    if (state().step === "ready") endOfVisit({ note: "Please sign in again. Your page is still here." });
  }

  /** The server refused `used`. Several requests can be refused at once; they share one renewal. */
  async function tokenAfter(used, during) {
    const now = await idToken({ during });
    if (now !== used) return now; // another request was faster
    if (!renewing) {
      const mine = idToken({ renew: true, during }).finally(() => renewing === mine && (renewing = null));
      renewing = mine;
    }
    return renewing;
  }

  async function continueWith({ nextStep }) {
    if (nextStep.signInStep === "DONE") {
      if (!(await idToken())) throw new SignInProblem("Something went wrong. Please try again.");
    } else if (nextStep.signInStep === "CONFIRM_SIGN_IN_WITH_NEW_PASSWORD_REQUIRED") {
      set({ step: "newPassword", note: "" });
    } else if (nextStep.signInStep === "RESET_PASSWORD") {
      throw new SignInProblem("Your password has to be set again. Please ask the team.");
    } else {
      throw new SignInProblem("This account needs a step that this app does not have. Please ask the team.");
    }
  }

  return {
    demo: false,
    state,
    subscribe,

    /** When the page opens: is someone still signed in? */
    async start() {
      set({ step: "starting" });
      try {
        // Without a role: perhaps someone has given them one since this token was made.
        if ((await idToken()) && !state().person.roles.length) await idToken({ renew: true });
      } catch {
        return set({ step: "offline" });
      }
      if (state().step === "starting") set({ step: "signIn", person: null, note: "" });
    },

    async signIn(email, password) {
      try {
        if (await tokens()) await library.signOut(); // whoever was in this tab before
        // The user pool tells Ravi@ and ravi@ apart, and phones like to write the first one.
        await continueWith(await library.signIn({ username: email.trim().toLowerCase(), password }));
      } catch (problem) {
        throw inWords(problem);
      }
    },

    /** The first sign-in after an invitation: the password from the email has to be replaced. */
    async setNewPassword(password) {
      try {
        await continueWith(await library.confirmSignIn({ challengeResponse: password }));
      } catch (problem) {
        // Cognito waits only three minutes for the new password.
        if (!["NotAuthorizedException", "SignInException"].includes(problem.name)) throw inWords(problem);
        const note = "That took a little too long. Please start again with the password from the email.";
        set({ step: "signIn", note });
      }
    },

    pickRole(role) {
      const { person } = state();
      memory.write({ [person.id]: role });
      set({ step: "ready", person: { ...person, role } });
    },

    async signOut() {
      endOfVisit({ person: null, note: "" }); // first, so nothing is shown or sent any more
      memory.write(null);
      await library.signOut();
    },

    /** Sends a request with the token. `request` gets the headers and returns the answer of fetch(). */
    async send(request) {
      if (state().step !== "ready") throw new SignedOut();
      const during = visit;

      let token = await idToken({ during });
      for (const attempt of ["first", "after a renewal"]) {
        if (!token) break;
        const answer = await request({ Authorization: token });
        if (answer.status !== 401) return answer;
        // A 401 means that nothing was done, so it is safe to send any request once more.
        if (attempt === "first") token = await tokenAfter(token, during);
      }
      if (during === visit) fallAsleep();
      throw new SignedOut();
    },
  };
}

/** What the library throws when Cognito does not know this sign-in any more. */
const SESSION_IS_OVER = [
  "NotAuthorizedException",
  "TokenRevokedException",
  "RefreshTokenReuseException",
  "UserNotFoundException",
  "UserNotConfirmedException",
  "PasswordResetRequiredException",
  "UserUnAuthenticatedException",
];

/** The claims of an ID token as a person. The same rule for the name as in src/blanket/auth.py. */
export function personFrom(claims) {
  const groups = claims["cognito:groups"] ?? [];
  const name = [claims.name, claims.email]
    .map((text) => (text ?? "").split("@")[0].replace(/\s+/g, " ").trim().slice(0, 60))
    .find(Boolean);
  return {
    id: claims.sub,
    name: name ?? "Someone",
    email: claims.email ?? "",
    roles: ROLES.filter((role) => groups.includes(`${role}s`)),
  };
}

function inWords(problem) {
  if (problem instanceof SignInProblem) return problem;
  const said = problem.message ?? "";
  const words = {
    NotAuthorizedException: /temporary password/i.test(said)
      ? "This first password has run out. Please ask the team for a new invitation."
      : /attempts exceeded/i.test(said)
        ? "Too many tries. Please wait a few minutes."
        : /disabled/i.test(said)
          ? "This account is switched off. Please ask the team."
          : "This email and this password do not fit together.",
    UserNotFoundException: "This email and this password do not fit together.",
    InvalidPasswordException: `Please take another password. ${said.split("policy: ")[1] ?? "It needs at least 10 characters"}.`,
    TooManyRequestsException: "It is very busy right now. Try again in a moment.",
    LimitExceededException: "Too many tries. Please wait a few minutes.",
    NetworkError: "No connection. Check your signal and try again.",
    RequestTimeoutError: "No connection. Check your signal and try again.",
  };
  return new SignInProblem(words[problem.name] ?? "Something went wrong. Please try again.");
}

// ------------------------------------------------------ the demo sign-in of the local API ---

const DEMO_ROLES = ["coordinator", "organiser", "volunteer"];
const isDemoPerson = (value) =>
  Boolean(DEMO_ROLES.includes(value?.role) && typeof value.name === "string" && value.name.trim());

/**
 * @param memories  where to look for the last person, best first
 * @param link      the part of the address after "?"
 */
export function demoSession(memories, link = "") {
  const { state, subscribe, set } = createState({ step: "starting", person: null, note: "" });

  function signIn({ role, name }) {
    const short = name.trim().slice(0, 60);
    for (const memory of memories) memory.write({ role, name: short });
    set({ step: "ready", person: { id: short, name: short, email: "", roles: [role], role } });
  }

  return {
    demo: true,
    state,
    subscribe,
    signIn,

    start() {
      // ?role=volunteer&name=Ravi signs in directly: handy for three windows side by side.
      const asked = Object.fromEntries(new URLSearchParams(link));
      const person = [asked, ...memories.map((memory) => memory.read())].find(isDemoPerson);
      if (person) signIn(person);
      else set({ step: "signIn" });
    },

    signOut() {
      for (const memory of memories) memory.write(null);
      set({ step: "signIn", person: null });
    },

    async send(request) {
      const { person } = state();
      if (!person) throw new SignedOut();
      // A header cannot hold a name in Hindi, so it travels percent-encoded.
      return request({ "X-Demo-User": encodeURIComponent(person.name), "X-Demo-Role": person.role });
    },
  };
}

// ----------------------------------------------------------------- what the browser keeps ---

const LAST_SIGN_IN = "blanket-run-last-sign-in";

/**
 * Cognito's tokens, for one tab. Each tab is its own person, so three windows can show three roles side
 * by side. A new tab starts with the last sign-in of this browser: it gets a copy of it.
 *
 * Signing out ends that sign-in in every tab that has a copy, and in no other tab. One sign-in is known by
 * its refresh token, which stays the same when the other tokens are renewed.
 *
 * @param tab        sessionStorage: what this tab keeps
 * @param browser    localStorage: the last sign-in, for the next new tab
 * @param otherTabs  a BroadcastChannel: here a tab says which sign-in has ended
 */
export function storageOfThisTab(tab, browser, otherTabs) {
  const mine = () => {
    const keys = Array.from({ length: tab.length }, (_, i) => tab.key(i));
    const tokens = keys.filter((key) => key.startsWith("CognitoIdentityServiceProvider."));
    return Object.fromEntries(tokens.map((key) => [key, tab.getItem(key)]));
  };
  const last = () => {
    try {
      return JSON.parse(browser.getItem(LAST_SIGN_IN)) ?? {};
    } catch {
      return {};
    }
  };
  const find = (tokens, name) => Object.entries(tokens).find(([key]) => key.endsWith(name))?.[1];
  const signIn = (tokens) => find(tokens, ".refreshToken");
  // Is the browser's copy this tab's own sign-in? Then this tab keeps it up to date.
  const isTheLast = () => signIn(mine()) === signIn(last()) && find(mine(), ".LastAuthUser") === find(last(), ".LastAuthUser");

  const started = "blanket-run-tab";
  if (!tab.getItem(started)) {
    for (const [key, value] of Object.entries(last())) tab.setItem(key, value);
    tab.setItem(started, "yes");
  }
  const forget = () => {
    for (const key of Object.keys(mine())) tab.removeItem(key);
  };
  otherTabs.onmessage = ({ data: ended }) => {
    // The next request finds no token and leads to the sign-in screen.
    if (ended === signIn(mine())) forget();
  };
  return {
    getItem: async (key) => tab.getItem(key),
    async setItem(key, value) {
      // A sign-in begins with the name of the person. Nothing of anyone who was in this tab before
      // stays, and from now on this is the last sign-in of the browser.
      const begins = key.endsWith(".LastAuthUser");
      if (begins && tab.getItem(key) !== value) forget();
      const wasTheLast = isTheLast();
      tab.setItem(key, value);
      if (begins || wasTheLast) browser.setItem(LAST_SIGN_IN, JSON.stringify(mine()));
    },
    async removeItem(key) {
      const [before, wasTheLast] = [signIn(mine()), isTheLast()];
      tab.removeItem(key);
      const after = signIn(mine());
      if (!before || after) return;
      otherTabs.postMessage(before); // this sign-in has ended
      if (wasTheLast) browser.removeItem(LAST_SIGN_IN);
    },
  };
}

function tokenStorage(page) {
  try {
    const otherTabs = page.BroadcastChannel ? new page.BroadcastChannel("blanket-run-sign-out") : { postMessage() {} };
    return storageOfThisTab(page.sessionStorage, page.localStorage, otherTabs);
  } catch {
    return inMemoryStorageAdapter; // this browser blocks storage: signed in until the page closes
  }
}

/** One small thing to remember. A private window may refuse; then it is just forgotten. */
function remember(page, store, key) {
  return {
    read() {
      try {
        return JSON.parse(page[store].getItem(key));
      } catch {
        return null;
      }
    },
    write(value) {
      try {
        if (value === null) page[store].removeItem(key);
        else page[store].setItem(key, JSON.stringify(value));
      } catch {
        // forgotten
      }
    },
  };
}

// ------------------------------------------------------------------------ the one in use ---

/**
 * @param page     the browser's window
 * @param Library  the tests put a stand-in here
 */
export function openSession({ userPoolId, clientId }, page, Library = CognitoAuth) {
  if (!userPoolId) {
    const key = "blanket-run-person";
    return demoSession([remember(page, "sessionStorage", key), remember(page, "localStorage", key)], page.location?.search);
  }
  const options = {
    userPoolId,
    clientId,
    tokenStorage: tokenStorage(page),
    tokenRefreshThreshold: 5 * 60, // a token lasts an hour; get the next one five minutes before
  };
  // false: the library does not sync tabs. Its sync is made for tabs that share one person. With one
  // person per tab, it makes a tab look signed out for a second when somebody signs in next door.
  return cognitoSession(new Library(options, undefined, false), remember(page, "sessionStorage", "blanket-run-role"));
}

// With a mistake in the settings the app does not start at all (App.jsx), so any session will do.
export const session = openSession(settingsProblems.length ? {} : settings, globalThis.window ?? {});
