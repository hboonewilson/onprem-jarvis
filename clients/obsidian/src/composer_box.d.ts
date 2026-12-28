/**
 * Types for the web page's text-box DOM (`web/composer_box.js`), which both
 * shells share: the box's measuring arithmetic is the same in Obsidian as on
 * the page, and is the kind of thing that diverges silently when copied.
 * esbuild resolves `jarvis-composer-box` to it.
 */

declare module "jarvis-composer-box" {
  /** Size the box to the text in it, through the CSSOM. */
  export function fitBox(win: Window, box: HTMLTextAreaElement): void;
  /** Wire a growing box to its form: `input` grows it, `Enter` submits it. */
  export function wireComposer(parts: {
    win: Window;
    box: HTMLTextAreaElement;
    form: HTMLFormElement;
    /** Override how the keyboard is judged; Obsidian knows its own host. */
    touch?: boolean;
  }): { fit: () => void };
}
