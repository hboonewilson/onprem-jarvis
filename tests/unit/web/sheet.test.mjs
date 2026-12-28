// The phone's context sheet closes on a deliberate swipe down, and snaps back
// otherwise (docs/plans/completed/plan-context-tray.md, slice 3).

import assert from "node:assert/strict";
import { test } from "node:test";

import { CLOSE_DISTANCE_PX, dragOffset, swipeCloses } from "../../../web/sheet.js";

test("swipeCloses_aLongPullDownCloses", () => {
  assert.equal(swipeCloses({ dy: CLOSE_DISTANCE_PX + 1, ms: 900 }), true);
});

test("swipeCloses_aShortSlowPullSnapsBack", () => {
  assert.equal(swipeCloses({ dy: 30, ms: 600 }), false);
});

test("swipeCloses_aShortFlickCloses", () => {
  assert.equal(swipeCloses({ dy: 40, ms: 60 }), true, "about 0.7 px per ms");
});

test("swipeCloses_upwardOrNoMovementNeverCloses", () => {
  assert.equal(swipeCloses({ dy: -200, ms: 100 }), false);
  assert.equal(swipeCloses({ dy: 0, ms: 0 }), false);
});

test("dragOffset_followsTheFingerDownButNotUp", () => {
  assert.equal(dragOffset(120), 120);
  assert.equal(dragOffset(-50), 0);
});
