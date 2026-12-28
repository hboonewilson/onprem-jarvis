/**
 * Selected text, quoted into a typed question (plan-obsidian-plugin, slice 5).
 *
 * A turn carries skills and file paths, not text, so the selection travels in
 * the message itself: the question first, then the passage. The note it came
 * from goes in the tray as well, so the agent can read around it. A voice
 * turn has no text to carry it, so the quote waits for a typed message.
 */

/** A selection, kept until the next typed message. */
export interface Quote {
  /** The note's name, e.g. "Jarvis.md". */
  note: string;
  text: string;
}

/** Longer selections are cut, so one message stays readable in the transcript. */
export const MAX_QUOTE_CHARS = 4000;
const PREVIEW_CHARS = 80;

/**
 * The selection as a quote, or null if it is only whitespace.
 *
 * @param selection The editor's selected text.
 * @param note The name of the note it came from.
 */
export function quoteOf(selection: string, note: string): Quote | null {
  const text = selection.trim();
  if (!text) return null;
  return { note, text: text.length > MAX_QUOTE_CHARS ? `${text.slice(0, MAX_QUOTE_CHARS).trimEnd()}…` : text };
}

/** The message to send: the question, then the passage as a Markdown quote. */
export function withQuote(question: string, quote: Quote): string {
  const passage = quote.text
    .split("\n")
    .map((line) => (line ? `> ${line}` : ">"))
    .join("\n");
  return `${question}\n\nAbout this passage from ${quote.note}:\n${passage}`;
}

/** What the panel shows of a waiting quote: its first line, cut short. */
export function quotePreview(quote: Quote): string {
  const [line, ...rest] = quote.text.split("\n");
  const shown = line.length > PREVIEW_CHARS ? `${line.slice(0, PREVIEW_CHARS).trimEnd()}…` : `${line}${rest.length > 0 ? " …" : ""}`;
  return `“${shown}” from ${quote.note}`;
}
