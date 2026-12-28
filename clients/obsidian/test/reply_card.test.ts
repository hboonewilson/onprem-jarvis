// The reply card's words, from the core's state.
import assert from "node:assert/strict";
import { test } from "node:test";

import { initialState, reduce } from "jarvis-core-state";
import type { State } from "jarvis-core";
import { EXCERPT_CHARS, replyCard } from "../src/reply_card.ts";

const server = (type: string, payload: object, turn: string | null = null) => ({
  type: "server.message",
  message: { type, turn, seq: null, payload },
});

/** Ready and idle, with `turn`'s reply in the transcript and kept by the bridge. */
function withReply(text: string, heard: boolean): State {
  let state = reduce(initialState(), { type: "connection.changed", status: "open" });
  state = reduce(state, server("hello.ack", { ready: true }));
  state = reduce(state, { type: "turn.started", turn: "t-1", mode: "text", text: "hi" });
  state = reduce(state, server("reply.final", { text }, "t-1"));
  state = reduce(state, server("reply.segment", { segment: 0, text }, "t-1"));
  if (heard) state = reduce(state, { type: "playback.changed", speaking: true, turn: "t-1" });
  state = reduce(state, { type: "playback.changed", speaking: false, turn: "t-1" });
  return reduce(state, server("status", { phase: "idle", label: "" }, "t-1")) as State;
}

test("a reply missed in the background offers Play reply", () => {
  const card = replyCard(withReply("It ranks running workouts.", false));

  assert.deepEqual(card, {
    missed: true,
    title: "Reply ready: it came in while you were away",
    button: "Play reply",
    excerpt: "It ranks running workouts.",
  });
});

test("a reply already heard offers Play again", () => {
  assert.equal(replyCard(withReply("Done.", true))?.button, "Play again");
});

test("a long reply is cut to an excerpt", () => {
  const excerpt = replyCard(withReply("word ".repeat(100), false))?.excerpt ?? "";

  assert.ok(excerpt.length <= EXCERPT_CHARS + 1);
  assert.ok(excerpt.endsWith("…"));
});

test("no card while a turn is running", () => {
  let state = withReply("Done.", false);
  state = reduce(state, { type: "turn.started", turn: "t-2", mode: "text", text: "again" }) as State;

  assert.equal(replyCard(state), null);
});
