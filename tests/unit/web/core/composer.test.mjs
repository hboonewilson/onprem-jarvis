import assert from "node:assert/strict";
import { test } from "node:test";

import { MAX_COMPOSER_ROWS, autoGrow, sendKey, touchKeyboard } from "../../../../web/core/composer.js";

/** A one-line box: 20px of line, 12px of padding and border together.
 *  Both numbers are border-box, as the host measures them. */
const box = { lineHeight: 20, extra: 12 };
const oneRow = box.lineHeight + box.extra;
const grown = (rows) => rows * box.lineHeight + box.extra;

test("autoGrow_emptyBox_isOneRowTallAndDoesNotScroll", () => {
  assert.deepEqual(autoGrow({ ...box, contentHeight: oneRow }), { height: oneRow, scroll: false });
});

test("autoGrow_twoLinesOfText_growsToFitThem", () => {
  assert.deepEqual(autoGrow({ ...box, contentHeight: grown(2) }), { height: grown(2), scroll: false });
});

test("autoGrow_exactlyTheRowLimit_fitsWithoutScrolling", () => {
  const full = grown(MAX_COMPOSER_ROWS);
  assert.deepEqual(autoGrow({ ...box, contentHeight: full }), { height: full, scroll: false });
});

test("autoGrow_pastTheRowLimit_stopsAtTheLimitAndScrolls", () => {
  const full = grown(MAX_COMPOSER_ROWS);
  assert.deepEqual(autoGrow({ ...box, contentHeight: full + 200 }), { height: full, scroll: true });
});

test("autoGrow_aSmallerLimit_isHonoured", () => {
  const found = autoGrow({ ...box, contentHeight: grown(6), maxRows: 3 });
  assert.deepEqual(found, { height: grown(3), scroll: true });
});

test("autoGrow_contentShorterThanOneRow_staysOneRowTall", () => {
  // A box measured while hidden reports nothing; it must not collapse to 0.
  assert.deepEqual(autoGrow({ ...box, contentHeight: 0 }), { height: oneRow, scroll: false });
});

test("autoGrow_anUnreadableLineHeight_fitsTheContentRatherThanReturningNaN", () => {
  // `getComputedStyle().lineHeight` is "normal" on an unstyled textarea, and
  // parseFloat("normal") is NaN. Growing freely beats a NaN height, which the
  // browser ignores, leaving a box that never grows at all.
  const found = autoGrow({ lineHeight: Number.NaN, extra: 12, contentHeight: 140 });
  assert.deepEqual(found, { height: 140, scroll: false });
});

const press = (key, modifiers = {}) => ({ key, shiftKey: false, altKey: false, ctrlKey: false, metaKey: false, isComposing: false, keyCode: 13, ...modifiers });

test("sendKey_enterWithAMouse_sends", () => {
  assert.equal(sendKey(press("Enter"), { touch: false }), "send");
});

test("sendKey_shiftEnterWithAMouse_addsANewLine", () => {
  assert.equal(sendKey(press("Enter", { shiftKey: true }), { touch: false }), "newline");
});

test("sendKey_altEnter_addsANewLine", () => {
  assert.equal(sendKey(press("Enter", { altKey: true }), { touch: false }), "newline");
});

test("sendKey_enterOnATouchScreen_addsANewLineRatherThanSending", () => {
  // A touch keyboard has no Shift, so sending on Return would make a second
  // line impossible to type. The Send button is the only way to send there.
  assert.equal(sendKey(press("Enter"), { touch: true }), "newline");
});

test("sendKey_ctrlEnterOnATouchScreen_sends", () => {
  // A phone or tablet with a hardware keyboard attached still has one way in.
  assert.equal(sendKey(press("Enter", { ctrlKey: true }), { touch: true }), "send");
});

test("sendKey_metaEnterWithAMouse_sends", () => {
  assert.equal(sendKey(press("Enter", { metaKey: true }), { touch: false }), "send");
});

test("sendKey_enterWhileAnImeIsComposing_doesNothing", () => {
  // Japanese, Chinese and Korean input commits a word with Enter. Sending
  // there would send half a sentence.
  assert.equal(sendKey(press("Enter", { isComposing: true }), { touch: false }), "ignore");
});

test("sendKey_enterReportedAsKeyCode229_doesNothing", () => {
  // Older WebKit sets no `isComposing`; 229 is its "the IME has this" code.
  assert.equal(sendKey(press("Enter", { keyCode: 229 }), { touch: false }), "ignore");
});

test("sendKey_shiftEnterWhileAnImeIsComposing_doesNothing", () => {
  assert.equal(sendKey(press("Enter", { shiftKey: true, isComposing: true }), { touch: false }), "ignore");
});

test("sendKey_anyOtherKey_doesNothing", () => {
  assert.equal(sendKey(press("a"), { touch: false }), "ignore");
  assert.equal(sendKey(press("Tab"), { touch: false }), "ignore");
});

test("touchKeyboard_aCoarsePointer_isATouchKeyboard", () => {
  const win = { matchMedia: (query) => ({ matches: query === "(pointer: coarse)" }) };
  assert.equal(touchKeyboard(win), true);
});

test("touchKeyboard_aFinePointer_isNot", () => {
  const win = { matchMedia: () => ({ matches: false }), navigator: { maxTouchPoints: 0 } };
  assert.equal(touchKeyboard(win), false);
});

test("touchKeyboard_noMatchMedia_fallsBackToTheTouchPointCount", () => {
  assert.equal(touchKeyboard({ navigator: { maxTouchPoints: 5 } }), true);
  assert.equal(touchKeyboard({ navigator: {} }), false);
});

test("touchKeyboard_aTouchscreenLaptop_isNotATouchKeyboard", () => {
  // A fine pointer is present, so there is a real keyboard: Enter sends.
  const win = { matchMedia: (query) => ({ matches: query === "(pointer: fine)" }), navigator: { maxTouchPoints: 10 } };
  assert.equal(touchKeyboard(win), false);
});
