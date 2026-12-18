// The real library, set up the way the app sets it up (openSession), against a tiny server on this
// computer that plays Cognito. So an update of the library, or a lost setting of ours, shows here.

import assert from "node:assert/strict";
import { createServer } from "node:http";
import { test } from "node:test";

import { CognitoAuth } from "amazon-cognito-identity-js";

import { openSession, SignedOut } from "../src/session.js";

const SETTINGS = { userPoolId: "ap-south-1_AbCdEf123", clientId: "client123" };
const KEYS = `CognitoIdentityServiceProvider.${SETTINGS.clientId}`;

const part = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");
function token(name, secondsLeft) {
  const now = Math.floor(Date.now() / 1000);
  const claims = { sub: "id-1", jti: name, origin_jti: "o", name, "cognito:groups": ["volunteers"], iat: now, exp: now + secondsLeft };
  return [part({ alg: "RS256" }), part(claims), "x"].join(".");
}
const nameIn = (jwt) => JSON.parse(Buffer.from(jwt.split(".")[1], "base64url")).name;

class Storage {
  entries = new Map();
  get length() {
    return this.entries.size;
  }
  key = (index) => [...this.entries.keys()][index];
  getItem = (key) => this.entries.get(key) ?? null;
  setItem = (key, value) => void this.entries.set(key, value);
  removeItem = (key) => void this.entries.delete(key);
}

/** A browser with Ravi signed in, his token `secondsLeft` from its end, and a Cognito that says `answer`. */
async function browser(t, secondsLeft, answer) {
  const calls = [];
  const cognito = createServer((request, response) => {
    const operation = request.headers["x-amz-target"].split(".")[1];
    calls.push(operation);
    const [status, body] = operation === "RevokeToken" ? [200, {}] : answer();
    response.writeHead(status, { "Content-Type": "application/x-amz-json-1.1" }).end(JSON.stringify(body));
  });
  await new Promise((ready) => cognito.listen(0, "127.0.0.1", ready));
  t.after(() => cognito.close());
  class Library extends CognitoAuth {
    constructor(options, ...more) {
      super({ ...options, endpoint: `http://127.0.0.1:${cognito.address().port}` }, ...more);
    }
  }

  const localStorage = new Storage();
  const channels = [];
  class BroadcastChannel {
    constructor() {
      channels.push(this);
    }
    postMessage(data) {
      for (const other of channels) if (other !== this) other.onmessage?.({ data });
    }
  }
  async function openTab() {
    const page = { sessionStorage: new Storage(), localStorage, BroadcastChannel, location: { search: "" } };
    const session = openSession(SETTINGS, page, Library);
    await session.start();
    const sent = [];
    const ask = (status = 200) =>
      session.send(async (headers) => {
        sent.push(nameIn(headers.Authorization));
        return { status: typeof status === "function" ? status(sent.length) : status };
      });
    return { session, sent, ask, page };
  }

  localStorage.setItem(
    "blanket-run-last-sign-in",
    JSON.stringify({
      [`${KEYS}.LastAuthUser`]: "ravi",
      [`${KEYS}.ravi.idToken`]: token("old", secondsLeft),
      [`${KEYS}.ravi.accessToken`]: token("old", secondsLeft),
      [`${KEYS}.ravi.refreshToken`]: "refresh",
    }),
  );
  return { calls, openTab, localStorage };
}

const renewed = () => [200, { AuthenticationResult: { IdToken: token("new", 3600), AccessToken: token("new", 3600) } }];
const down = () => [500, { __type: "InternalErrorException", message: "down" }];
const unknown = () => [400, { __type: "NotAuthorizedException", message: "Refresh Token has been revoked" }];

test("with more than five minutes left, a request goes out with the token as it is", async (t) => {
  const { calls, openTab } = await browser(t, 6 * 60, renewed);
  const tab = await openTab();
  await tab.ask();
  assert.deepEqual([tab.sent, calls, tab.session.state().step], [["old"], [], "ready"]);
});

test("in the last five minutes the token is renewed first, without anyone noticing", async (t) => {
  const { calls, openTab } = await browser(t, 4 * 60, renewed);
  const tab = await openTab();
  await tab.ask();
  await tab.ask();
  assert.deepEqual([tab.sent, calls], [["new", "new"], ["GetTokensFromRefreshToken"]]);
});

test("if that does not work, the old token is used for as long as it is valid", async (t) => {
  const { openTab } = await browser(t, 4 * 60, down);
  const tab = await openTab();
  await tab.ask();
  assert.deepEqual([tab.sent, tab.session.state().step], [["old"], "ready"]);
});

test("a 401 renews the token, and if Cognito does not know the sign-in any more, the sign-in screen comes", async (t) => {
  const { calls, openTab, localStorage } = await browser(t, 30 * 60, unknown);
  const tab = await openTab();
  await assert.rejects(tab.ask(401), SignedOut);
  assert.deepEqual([tab.sent, calls], [["old"], ["GetTokensFromRefreshToken"]]);
  assert.deepEqual([tab.session.state().step, tab.session.state().person.name], ["signIn", "old"]);
  assert.equal(localStorage.length, 0, "and the browser forgets the sign-in");
});

test("a 401 with a sign-in that Cognito still knows: one new token, one more try", async (t) => {
  const { calls, openTab } = await browser(t, 30 * 60, renewed);
  const tab = await openTab();
  assert.equal((await tab.ask((attempt) => (attempt === 1 ? 401 : 200))).status, 200);
  assert.deepEqual([tab.sent, calls], [["old", "new"], ["GetTokensFromRefreshToken"]]);
});

test("signing out ends the sign-in at Cognito, in this tab and in a tab that has a copy of it", async (t) => {
  const { calls, openTab, localStorage } = await browser(t, 30 * 60, renewed);
  const [one, two] = [await openTab(), await openTab()];
  await one.ask();
  await two.ask();
  await one.session.signOut();
  assert.deepEqual(calls, ["RevokeToken"]);
  await assert.rejects(two.ask(), SignedOut);
  assert.deepEqual([one.session.state().person, two.session.state().step, two.sent], [null, "signIn", ["old"]]);
  assert.equal(localStorage.length, 0);
  assert.equal((await openTab()).session.state().step, "signIn", "a new tab starts with nobody");
});
