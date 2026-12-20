import assert from "node:assert/strict";
import { test } from "node:test";

import { itemsText, kmText, minutesText, timeText, WHY_LEFT } from "../src/words.js";

test("items read like a sentence", () => {
  assert.equal(itemsText({ blanket: 1 }), "1 blanket");
  assert.equal(itemsText({ jacket: 10, blanket: 25 }), "25 blankets and 10 jackets");
  assert.equal(itemsText({ blanket: 2, sleeping_bag: 1, family_kit: 3 }), "2 blankets, 1 sleeping bag and 3 family kits");
  assert.equal(itemsText({}), "nothing");
});

test("a time is said the way people say it", () => {
  const now = new Date(2026, 11, 18, 21, 0);
  assert.match(timeText(new Date(2026, 11, 18, 21, 40).toISOString(), now), /^9:40/);
  assert.match(timeText(new Date(2026, 11, 19, 0, 30).toISOString(), now), /^12:30/);
  assert.match(timeText(new Date(2026, 11, 19, 11, 0).toISOString(), now), /^tomorrow 11:00/);
  assert.match(timeText(new Date(2026, 11, 25, 7, 0).toISOString(), now), /^25 Dec, 7:00/);
});

test("a countdown always shows two digits for the seconds", () => {
  assert.equal(minutesText(1102), "18:22");
  assert.equal(minutesText(61), "1:01");
  assert.equal(minutesText(0), "0:00");
});

test("short ways are in metres", () => {
  assert.equal(kmText(0.42), "400 m");
  assert.equal(kmText(4.157), "4.2 km");
});

test("a shelter that needs fewer is not said to be full or closed", () => {
  // These three sentences are read as "Kashmere Gate …". A lowered shelter is still open.
  assert.deepEqual(Object.keys(WHY_LEFT).sort(), ["CLOSED", "FILLED", "LOWERED"]);
  assert.equal(new Set(Object.values(WHY_LEFT)).size, 3);
  assert.equal(WHY_LEFT.LOWERED, "needs fewer of these now");
  assert.equal(WHY_LEFT["NEED_LOWERED".replace("NEED_", "")], WHY_LEFT.LOWERED);
});
