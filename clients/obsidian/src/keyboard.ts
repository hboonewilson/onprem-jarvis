/**
 * The phone's keyboard, which moves the layout under the panel.
 *
 * iOS never says "the keyboard is up". It shrinks the visual viewport and
 * leaves the window's own height alone, so the only sign is the difference
 * between the two. Version 0.0.6 put the text box and the tray at the panel's
 * foot, where the keyboard covered them; a layout fault that happens only
 * with the keyboard up has nothing in the bridge log to pin it to.
 *
 * The transition is what ships, not the height: no name in `SHIPPED_FIELDS`
 * (`web/core/diagnostics.js`) means a pixel measurement, and adding one is a
 * protocol change on both sides.
 */

/**
 * A viewport this much shorter than the window means the keyboard.
 *
 * Obsidian's own banners and a desktop's scrollbars take tens of pixels; a
 * phone keyboard takes a third of the screen.
 */
export const KEYBOARD_MIN_PX = 120;

/** Follows the visual viewport, and reports only when the keyboard changed. */
export class KeyboardWatch {
  private shown = false;

  /**
   * What changed since the last measurement.
   *
   * @param windowHeight `window.innerHeight`.
   * @param viewportHeight `window.visualViewport.height`.
   * @returns "shown" or "hidden" on a change, else null: the keyboard's own
   *   height changes as it predicts words, and that is not an event.
   */
  measure(windowHeight: number, viewportHeight: number): "shown" | "hidden" | null {
    const shown = windowHeight - viewportHeight >= KEYBOARD_MIN_PX;
    if (shown === this.shown) return null;
    this.shown = shown;
    return shown ? "shown" : "hidden";
  }
}
