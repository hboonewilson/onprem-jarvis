/**
 * The reply card: the latest reply, offered again with a play button. A reply
 * missed in the background says so; one already heard can be played again.
 * The core decides whether a reply is replayable (`replayableReply`); this
 * only picks the words.
 */

import { replayableReply, type State } from "jarvis-core";

/** How much of the reply the card shows; the conversation has the rest. */
export const EXCERPT_CHARS = 140;

export interface ReplyCard {
  missed: boolean;
  title: string;
  button: string;
  excerpt: string;
}

/**
 * The card to show for `state`, or null when no reply can be played now.
 *
 * @param state From the core.
 */
export function replyCard(state: State): ReplyCard | null {
  const reply = replayableReply(state);
  if (reply === null) return null;
  const text = state.entries.findLast((e) => e.role === "agent" && e.turn === reply.turn)?.text ?? "";
  return {
    missed: reply.missed,
    title: reply.missed ? "Reply ready: it came in while you were away" : "Last reply",
    button: reply.missed ? "Play reply" : "Play again",
    excerpt: text.length > EXCERPT_CHARS ? `${text.slice(0, EXCERPT_CHARS).trimEnd()}…` : text,
  };
}
