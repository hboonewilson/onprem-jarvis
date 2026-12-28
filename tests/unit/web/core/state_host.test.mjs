// The reducer: a reply that plays while the host app is in the background was
// not heard, so it stays replayable as missed.

import assert from "node:assert/strict";
import { test } from "node:test";

import { initialState, reduce } from "../../../../web/core/state.js";
import { replayableReply, voicePhase } from "../../../../web/core/voice.js";

const server = (type, payload, turn = null) => ({ type: "server.message", message: { type, turn, seq: null, payload } });

function readyState() {
  let state = reduce(initialState(), { type: "connection.changed", status: "open" });
  return reduce(state, server("hello.ack", { ready: true }));
}

const hidden = (state) => reduce(state, { type: "host.visibility", visible: false });
const shown = (state) => reduce(state, { type: "host.visibility", visible: true });
const speaks = (state, turn) => reduce(state, { type: "playback.changed", speaking: true, turn });
const stops = (state, turn) => reduce(state, { type: "playback.changed", speaking: false, turn });
/** Idle again, with `turn` as the reply the bridge keeps. */
const kept = (state, turn) => ({ ...state, lastReply: { turn } });

test("initialState_hostIsVisible", () => {
  assert.equal(initialState().hostHidden, false);
});

test("hostVisibility_tracksTheHost", () => {
  const away = hidden(readyState());

  assert.equal(away.hostHidden, true);
  assert.equal(shown(away).hostHidden, false);
});

test("playbackStartedWhileHidden_doesNotCountAsHeard", () => {
  const state = kept(stops(speaks(hidden(readyState()), "t-1"), "t-1"), "t-1");

  assert.equal(state.heardTurn, null);
  assert.deepEqual(replayableReply(shown(state)), { turn: "t-1", missed: true });
});

test("hiddenWhileSpeaking_forgetsTheReplyWasHeard", () => {
  const playing = speaks(readyState(), "t-1");
  assert.equal(playing.heardTurn, "t-1");

  const state = kept(stops(hidden(playing), "t-1"), "t-1");

  assert.equal(state.heardTurn, null);
  assert.equal(voicePhase(shown(state)), "missed");
});

test("hiddenWhileIdle_keepsAHeardReplyHeard", () => {
  const heard = kept(stops(speaks(readyState(), "t-1"), "t-1"), "t-1");

  const state = shown(hidden(heard));

  assert.equal(state.heardTurn, "t-1");
  assert.equal(voicePhase(state), "ready");
});
