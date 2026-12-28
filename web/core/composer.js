/**
 * The text box's two decisions: how tall it should be, and what a key means.
 *
 * Both clients had the same defect — a single-line `<input>`, which cannot
 * hold a newline at all — and neither has a reason to answer these questions
 * differently, so the answers live here rather than in two sets of listeners
 * (docs/plans/completed/plan-composer-multiline.md).
 *
 * Both functions are pure. A host measures its element, asks, and applies the
 * answer; nothing here touches the DOM.
 */

/** How tall the box may grow before it scrolls instead. */
export const MAX_COMPOSER_ROWS = 8;

/**
 * How tall the box should be for the text in it.
 *
 * `contentHeight` and `extra` are both in the box model `height` is set in.
 * A host with `box-sizing: border-box` clears the height it set, reads
 * `scrollHeight` (the text plus the vertical padding, but not the border) and
 * adds the border to it; `extra` is then the padding and the border together.
 *
 * @param {object} measured
 * @param {number} measured.contentHeight The element's `scrollHeight`, in px.
 * @param {number} measured.lineHeight One line of text, in px.
 * @param {number} measured.extra Vertical padding and border together, in px.
 * @param {number} [measured.maxRows] Rows to grow to; `MAX_COMPOSER_ROWS`.
 * @returns {{height: number, scroll: boolean}} The height to set, and whether
 *   the box must scroll because the text no longer fits.
 */
export function autoGrow({ contentHeight, lineHeight, extra, maxRows = MAX_COMPOSER_ROWS }) {
  // `getComputedStyle().lineHeight` is "normal" on an unstyled textarea, which
  // parses to NaN. A NaN height is ignored by the browser, leaving a box that
  // never grows; fitting the content is wrong-but-usable, which is better.
  if (!Number.isFinite(lineHeight) || lineHeight <= 0) {
    return { height: contentHeight, scroll: false };
  }
  const one = lineHeight + extra;
  const most = maxRows * lineHeight + extra;
  return { height: Math.min(Math.max(contentHeight, one), most), scroll: contentHeight > most };
}

/** What a key press in the box should do. */
const SEND = "send";
const NEWLINE = "newline";
const IGNORE = "ignore";

/**
 * What an `Enter` press means, given the keyboard the user has.
 *
 * `newline` and `ignore` both leave the event alone, but they are not the
 * same answer: `ignore` means an input method editor is mid-word and owns
 * this key. A host that ever inserts a newline itself must not do it then,
 * and a test that cannot tell the two apart cannot catch that.
 *
 * @param {object} event A `KeyboardEvent`, or anything with its fields.
 * @param {object} keyboard
 * @param {boolean} keyboard.touch The user types on a touch screen.
 * @returns {"send"|"newline"|"ignore"}
 */
export function sendKey(event, { touch }) {
  if (event.key !== "Enter") return IGNORE;
  // 229 is older WebKit's "the IME has this key", where `isComposing` is unset.
  if (event.isComposing || event.keyCode === 229) return IGNORE;
  if (event.ctrlKey || event.metaKey) return SEND;
  if (event.shiftKey || event.altKey) return NEWLINE;
  // A touch keyboard has no Shift, so sending on Return would leave no way to
  // type a second line. There, the Send button is the only way to send.
  return touch ? NEWLINE : SEND;
}

/**
 * True when this window's main keyboard is an on-screen one.
 *
 * A coarse pointer means a finger. A laptop with a touch screen reports a
 * fine pointer as well, and has a real keyboard, so it is not one of these.
 *
 * @param {object} win The window the box lives in.
 */
export function touchKeyboard(win) {
  if (typeof win.matchMedia === "function") {
    if (win.matchMedia("(pointer: coarse)").matches) return true;
    if (win.matchMedia("(pointer: fine)").matches) return false;
  }
  return (win.navigator?.maxTouchPoints ?? 0) > 0;
}
