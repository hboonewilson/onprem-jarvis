/**
 * The phone's context sheet: a panel that slides up from the bottom, closed
 * by a swipe down on its handle or header (docs/plans/completed/plan-context-tray.md,
 * slice 3). `swipeCloses` and `dragOffset` are pure; `followSwipe` wires
 * them to touch events and is verified by hand on the iPhone.
 */

/** A pull this far down closes the sheet, however slow. */
export const CLOSE_DISTANCE_PX = 100;
/** A flick at least this fast closes it, however short. */
const CLOSE_SPEED_PX_PER_MS = 0.5;
/** Shorter than this is a tap, not a flick. */
const MIN_FLICK_PX = 24;

/** Whether a swipe that moved `dy` px down in `ms` closes the sheet. */
export function swipeCloses({ dy, ms }) {
  if (dy <= 0) return false;
  if (dy >= CLOSE_DISTANCE_PX) return true;
  return dy >= MIN_FLICK_PX && ms > 0 && dy / ms >= CLOSE_SPEED_PX_PER_MS;
}

/** How far the sheet follows the finger: down only. */
export function dragOffset(dy) {
  return Math.max(0, dy);
}

/**
 * Let `grip` drag `sheet` down, and call `close` when the swipe means it.
 *
 * @param {HTMLElement} grip Where a swipe starts: the handle and header.
 * @param {HTMLElement} sheet The panel that moves with the finger.
 * @param {() => void} close Closes the sheet (a state change; CSS animates it).
 * @param {() => number} now Milliseconds, e.g. `performance.now`.
 */
export function followSwipe(grip, sheet, close, now) {
  let start = null;
  grip.addEventListener("touchstart", (event) => {
    start = { y: event.touches[0].clientY, at: now() };
    sheet.style.transition = "none";
  }, { passive: true });
  grip.addEventListener("touchmove", (event) => {
    if (start === null) return;
    sheet.style.transform = `translateY(${dragOffset(event.touches[0].clientY - start.y)}px)`;
  }, { passive: true });
  grip.addEventListener("touchend", (event) => {
    if (start === null) return;
    const dy = event.changedTouches[0].clientY - start.y;
    const ms = now() - start.at;
    start = null;
    sheet.style.transition = "";
    sheet.style.transform = "";
    if (swipeCloses({ dy, ms })) close();
  });
}
