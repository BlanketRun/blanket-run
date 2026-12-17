// What we expect of the real library, so that an update cannot change it without us noticing. A tiny
// server on this computer plays the one call of Cognito that renews a token.

import assert from "node:assert/strict";
import { createServer } from "node:http";
import { test } from "node:test";

import { CognitoAuth } from "amazon-cognito-identity-js";

const CLIENT = "client123";
const KEYS = `CognitoIdentityServiceProvider.${CLIENT}`;

const part = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");
function token(name, secondsLeft) {
  const now = Math.floor(Date.now() / 1000);
  return [part({ alg: "RS256" }), part({ sub: "id-1", jti: name, name, iat: now, exp: now + secondsLeft }), "x"].join(".");
}

async function signedIn(t, secondsLeft, answer) {
  const calls = [];
  const cognito = createServer((request, response) => {
    calls.push(request.headers["x-amz-target"].split(".")[1]);
    const [status, body] = answer();
    response.writeHead(status, { "Content-Type": "application/x-amz-json-1.1" }).end(JSON.stringify(body));
  });
  await new Promise((ready) => cognito.listen(0, "127.0.0.1", ready));
  t.after(() => cognito.close());
  const store = new Map([
    [`${KEYS}.LastAuthUser`, "ravi"],
    [`${KEYS}.ravi.idToken`, token("old", secondsLeft)],
    [`${KEYS}.ravi.accessToken`, token("old", secondsLeft)],
    [`${KEYS}.ravi.refreshToken`, "refresh"],
  ]);
  const library = new CognitoAuth(
    {
      userPoolId: "ap-south-1_AbCdEf123",
      clientId: CLIENT,
      endpoint: `http://127.0.0.1:${cognito.address().port}`,
      tokenRefreshThreshold: 5 * 60,
      tokenStorage: {
        getItem: async (key) => store.get(key) ?? null,
        setItem: async (key, value) => void store.set(key, value),
        removeItem: async (key) => void store.delete(key),
      },
    },
    undefined,
    false,
  );
  const name = async (options) => (await library.fetchAuthSession(options)).tokens?.idToken.payload.name;
  return { name, calls, store };
}

const renewed = () => [200, { AuthenticationResult: { IdToken: token("new", 3600), AccessToken: token("new", 3600) } }];

test("a token is renewed five minutes before its end, and not earlier", async (t) => {
  const early = await signedIn(t, 6 * 60, renewed);
  assert.equal(await early.name(), "old");
  assert.deepEqual(early.calls, []);
  const late = await signedIn(t, 4 * 60, renewed);
  assert.equal(await late.name(), "new");
  assert.deepEqual(late.calls, ["GetTokensFromRefreshToken"]);
});

test("if renewing early does not work, the old token is used as long as it is valid", async (t) => {
  const { name } = await signedIn(t, 4 * 60, () => [500, { __type: "InternalErrorException", message: "down" }]);
  assert.equal(await name(), "old");
});

test("when Cognito does not know the sign-in any more there are no tokens, and they are forgotten", async (t) => {
  const { name, store } = await signedIn(t, 4 * 60, () => [400, { __type: "NotAuthorizedException", message: "revoked" }]);
  assert.equal(await name({ forceRefresh: true }), undefined);
  assert.equal(store.size, 0);
});
