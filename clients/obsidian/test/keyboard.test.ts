// The phone's keyboard, which moves the layout under the panel.
//
// iOS does not say "the keyboard is up": it shrinks the visual viewport and
// leaves the window's own height alone. A layout fault that only happens with
// the keyboard up (0.0.6: the text box ended under it) has nothing in the log
// to pin it to, so the two transitions are logged.
import assert from "node:assert/strict";
import { test } from "node:test";

import { KEYBOARD_MIN_PX, KeyboardWatch } from "../src/keyboard.ts";

const PHONE = 844;

test("a viewport shrunk by a keyboard reports it appearing", () => {
  assert.equal(new KeyboardWatch().measure(PHONE, PHONE - KEYBOARD_MIN_PX), "shown");
});

test("the keyboard staying up reports nothing further", () => {
  const watch = new KeyboardWatch();
  watch.measure(PHONE, 400);

  assert.equal(watch.measure(PHONE, 420), null, "the keyboard's own height changes as it predicts words");
});

test("the viewport coming back reports the keyboard hiding", () => {
  const watch = new KeyboardWatch();
  watch.measure(PHONE, 400);

  assert.equal(watch.measure(PHONE, PHONE), "hidden");
});

test("a viewport never shrunk reports nothing", () => {
  assert.equal(new KeyboardWatch().measure(PHONE, PHONE), null);
});

// A desktop's scrollbars and Obsidian's own banners take tens of pixels and
// are not a keyboard.
test("a small difference is not a keyboard", () => {
  assert.equal(new KeyboardWatch().measure(PHONE, PHONE - KEYBOARD_MIN_PX + 1), null);
});
