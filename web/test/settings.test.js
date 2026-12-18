import assert from "node:assert/strict";
import { test } from "node:test";

import { problemsWith, read } from "../src/settings.js";

const AWS = {
  VITE_API_URL: "https://abc.execute-api.ap-south-1.amazonaws.com/v1/",
  VITE_USER_POOL_ID: " ap-south-1_AbCdEf123 ", // copied with a space
  VITE_USER_POOL_CLIENT_ID: "abc123",
};
const problems = (env) => problemsWith(read(env));

test("a deployed page needs the address, the user pool and the client", () => {
  assert.deepEqual(problems(AWS), []);
  assert.equal(read(AWS).api, "https://abc.execute-api.ap-south-1.amazonaws.com/v1");
  assert.equal(read(AWS).userPoolId, "ap-south-1_AbCdEf123");
  assert.deepEqual(problems({}), ["VITE_API_URL is missing."]);
});

test("the demo sign-in is only for the API on this computer", () => {
  assert.deepEqual(problems({ DEV: true }), []);
  assert.deepEqual(problems({ VITE_API_URL: "http://localhost:8000" }), []);
  assert.deepEqual(problems({ VITE_API_URL: AWS.VITE_API_URL }), [
    "VITE_USER_POOL_ID is missing.",
    "VITE_USER_POOL_CLIENT_ID is missing.",
  ]);
});

test("with a user pool the API address has to be said: the local API knows no accounts", () => {
  const pool = { VITE_USER_POOL_ID: "ap-south-1_AbCdEf123", VITE_USER_POOL_CLIENT_ID: "abc123" };
  assert.deepEqual(problems({ DEV: true, ...pool }), ["VITE_API_URL is missing."]);
  assert.deepEqual(problems({ DEV: true, ...pool, VITE_API_URI: AWS.VITE_API_URL }), ["VITE_API_URL is missing."]); // a typo
  assert.deepEqual(problems({ DEV: true, ...pool, VITE_API_URL: "http://localhost:9001" }), []); // said on purpose
});

test("half a user pool is a mistake, not a reason to fall back to the demo", () => {
  const local = { VITE_API_URL: "http://localhost:8000" };
  assert.deepEqual(problems({ ...local, VITE_USER_POOL_ID: "ap-south-1_AbCdEf123" }), ["VITE_USER_POOL_CLIENT_ID is missing."]);
  assert.deepEqual(problems({ ...local, VITE_USER_POOL_CLIENT_ID: "abc123" }), ["VITE_USER_POOL_ID is missing."]);
  assert.match(problems({ ...AWS, VITE_USER_POOL_ID: "abc123" })[0], /should look like/);
});
