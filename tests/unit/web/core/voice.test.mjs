import assert from "node:assert/strict";
import { test } from "node:test";

import { initialState } from "../../../../web/core/state.js";
import { VOICE_PHASES, mainAction, replayableReply, voicePhase } from "../../../../web/core/voice.js";

/** Connected, ready and idle, with `changes` on top. */
const idle = (changes = {}) => ({ ...initialState(), connection: "open", ready: true, ...changes });

test("voicePhase_eachState_namesItsPhase", () => {
  const cases = [
    [{ ...initialState(), connection: "reconnecting" }, "offline"],
    [{ ...initialState(), connection: "open" }, "starting"],
    [idle({ turn: "t-1", recording: true }), "listening"],
    [idle({ error: { code: "playback_blocked" } }), "reply_blocked"],
    [idle({ turn: "t-1", answered: true, speaking: true }), "speaking"],
    [idle({ turn: "t-1", answered: true }), "preparing"],
    [idle({ turn: "t-1" }), "thinking"],
    [idle({ micMuted: true }), "muted"],
    [idle({ lastReply: { turn: "t-1" }, heardTurn: null }), "missed"],
    [idle({ lastReply: { turn: "t-1" }, heardTurn: "t-1" }), "ready"],
    [idle(), "ready"],
  ];

  for (const [state, phase] of cases) assert.equal(voicePhase(state), phase, phase);
  assert.deepEqual(new Set(cases.map(([, phase]) => phase)), new Set(VOICE_PHASES));
});

test("mainAction_followsThePhase", () => {
  assert.deepEqual(mainAction({ ...initialState(), connection: "connecting" }), { action: "talk", disabled: true });
  assert.deepEqual(mainAction(idle()), { action: "talk", disabled: false });
  assert.deepEqual(mainAction(idle({ turn: "t-1", recording: true })), { action: "send", disabled: false });
  assert.deepEqual(mainAction(idle({ turn: "t-1" })), { action: "interrupt", disabled: false });
  assert.deepEqual(mainAction(idle({ error: { code: "playback_blocked" } })), { action: "replay", disabled: false });
  assert.deepEqual(mainAction(idle({ micMuted: true })), { action: "talk", disabled: true });
});

test("mainAction_returnsACopy_soACallerCannotChangeTheTable", () => {
  mainAction(idle()).disabled = true;

  assert.equal(mainAction(idle()).disabled, false);
});

test("replayableReply_onlyWhenIdleAndConnected", () => {
  const last = { lastReply: { turn: "t-1" }, heardTurn: "t-1" };

  assert.deepEqual(replayableReply(idle(last)), { turn: "t-1", missed: false });
  assert.deepEqual(replayableReply(idle({ ...last, heardTurn: "t-0" })), { turn: "t-1", missed: true });
  assert.equal(replayableReply(idle()), null);
  assert.equal(replayableReply(idle({ ...last, turn: "t-2" })), null);
  assert.equal(replayableReply(idle({ ...last, speaking: true })), null);
  assert.equal(replayableReply(idle({ ...last, connection: "reconnecting" })), null);
  assert.equal(replayableReply(idle({ ...last, error: { code: "playback_blocked" } })), null);
});
