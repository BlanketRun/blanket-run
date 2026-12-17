import assert from "node:assert/strict";
import { test } from "node:test";

import { addItems, byUrgency, isActive, newsInRuns, secondsLeftNow, withJustAdded } from "../src/logic.js";

const claimed = { runId: "run-1", needId: "need-1", status: "CLAIMED" };

test("a run I just claimed stays on screen while the server does not list it yet", () => {
  assert.deepEqual(withJustAdded([], claimed, "runId"), [claimed]);
});

test("once the server lists it, the server's copy is shown, so a reroute is not hidden", () => {
  const moved = { ...claimed, needId: "need-2", status: "IN_TRANSIT" };
  assert.deepEqual(withJustAdded([moved], claimed, "runId"), [moved]);
});

test("nothing is added when nothing was claimed", () => {
  assert.deepEqual(withJustAdded([claimed], null, "runId"), [claimed]);
});

test("the countdown runs from the moment the answer arrived and stops at zero", () => {
  assert.equal(secondsLeftNow(1200, 1_000_000, 1_000_000), 1200);
  assert.equal(secondsLeftNow(1200, 1_000_000, 1_061_000), 1139);
  assert.equal(secondsLeftNow(5, 1_000_000, 1_061_000), 0);
});

test("a new shelter, a return request and a cancelled run are news; a pickup is not", () => {
  const seen = (after) => newsInRuns([claimed], [{ ...claimed, ...after }]).length;
  assert.equal(seen({ needId: "need-2" }), 1);
  assert.equal(seen({ status: "RETURNING" }), 1);
  assert.equal(seen({ status: "CANCELLED" }), 1);
  assert.equal(seen({ status: "IN_TRANSIT" }), 0);
  assert.equal(seen({}), 0);
  assert.equal(newsInRuns([], [claimed]).length, 0);
});

test("a claim that ran out is not an active run", () => {
  assert.equal(isActive(claimed), true);
  assert.equal(isActive({ ...claimed, expired: true }), false);
  assert.equal(isActive({ ...claimed, status: "RETURNING" }), true);
  assert.equal(isActive({ ...claimed, status: "DELIVERED" }), false);
});

test("the most urgent need comes first, then the one that is due first", () => {
  const needs = [
    { id: 1, urgency: "low", needBy: "2026-12-18T01:00:00Z" },
    { id: 2, urgency: "critical", needBy: "2026-12-18T09:00:00Z" },
    { id: 3, urgency: "critical", needBy: "2026-12-18T03:00:00Z" },
  ];
  assert.deepEqual(needs.sort(byUrgency).map((need) => need.id), [3, 2, 1]);
});

test("items add up by kind", () => {
  assert.deepEqual(addItems({ blanket: 20 }, { blanket: 5, jacket: 2 }), { blanket: 25, jacket: 2 });
});
