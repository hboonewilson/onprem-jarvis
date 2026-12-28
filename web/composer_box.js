/**
 * The page's text box: it grows with the text, and Enter sends.
 *
 * The decisions are the core's (`core/composer.js`), shared with the Obsidian
 * plug-in. This file is only the DOM around them: measure the element, apply
 * the answer, and send. Verified by `tests/browser/composer.test.mjs` in a
 * real browser, because what it does is measure and style.
 */

import { autoGrow, sendKey, touchKeyboard } from "./core/index.js";

/**
 * The element's height and the text's, both as `height` is set: border-box.
 *
 * `scrollHeight` leaves out the border, so the border is added back; `extra`
 * is the padding and the border together, which is what a row of text sits
 * inside.
 */
function measure(win, box) {
  const style = win.getComputedStyle(box);
  const px = (name) => Number.parseFloat(style.getPropertyValue(name)) || 0;
  const border = px("border-top-width") + px("border-bottom-width");
  // Released so `scrollHeight` reports the text rather than the last answer.
  box.style.height = "auto";
  return {
    contentHeight: box.scrollHeight + border,
    lineHeight: Number.parseFloat(style.lineHeight),
    extra: px("padding-top") + px("padding-bottom") + border,
  };
}

/**
 * Size `box` to the text in it.
 *
 * @param {Window} win The window it lives in.
 * @param {HTMLTextAreaElement} box The text box.
 */
export function fitBox(win, box) {
  const { height, scroll } = autoGrow(measure(win, box));
  // Set through the CSSOM, not a `style` attribute in markup, which the page's
  // Content-Security-Policy forbids.
  box.style.height = `${height}px`;
  box.style.overflowY = scroll ? "auto" : "hidden";
}

/**
 * Wire a growing text box to its form.
 *
 * @param {object} parts
 * @param {Window} parts.win The window the box lives in.
 * @param {HTMLTextAreaElement} parts.box The text box.
 * @param {HTMLFormElement} parts.form The form it sits in.
 * @param {boolean} [parts.touch] Override how the keyboard is judged, for a
 *   host that knows better than a media query can.
 */
export function wireComposer({ win, box, form, touch = touchKeyboard(win) }) {
  const fit = () => fitBox(win, box);
  box.addEventListener("input", fit);
  box.addEventListener("keydown", (event) => {
    if (sendKey(event, { touch }) !== "send") return;
    // A newline would land in the box before the form's handler read it.
    event.preventDefault();
    form.requestSubmit();
  });
  fit();
  return { fit };
}
