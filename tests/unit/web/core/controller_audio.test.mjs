// Controller: reply audio on iOS (unlock in the tap, Play reply) and the turn
// that frees itself once its reply text is in.

import assert from "node:assert/strict";
import { test } from "node:test";

import { appRig as setup } from "./controller_rig.mjs";

test("onPlaybackError_blocked_offersReplayWithoutEndingTurn", () => {
  const { controller } = setup();
  controller.sendText("hi");

  controller.onPlaybackError(Object.assign(new Error("x"), { name: "NotAllowedError" }));

  assert.equal(controller.state.error.code, "playback_blocked");
  assert.match(controller.state.error.message, /Play reply/);
  assert.equal(controller.state.turn, "t-1");
});

test("onPlaybackError_otherFailure_namesItInsteadOfBlamingAutoplay", () => {
  const { controller } = setup();

  controller.onPlaybackError(Object.assign(new Error("x"), { name: "NotSupportedError" }));

  assert.equal(controller.state.error.code, "playback_failed");
  assert.match(controller.state.error.message, /NotSupportedError/);
});

// The unlock must still run synchronously inside the gesture — WebKit grants
// playback only in the gesture's own task — but it moved to the tap that sends
// (docs/plans/completed/plan-audio-session-contention.md).
test("tapMic_theSendTap_unlocksAudioBeforeItsFirstAwait", async () => {
  const { controller, player } = setup();
  await controller.tapMic();
  player.calls.length = 0;

  void controller.tapMic();

  assert.deepEqual(player.calls[0], ["unlock"]);
});

test("sendText_unlocksAudio", () => {
  const { controller, player } = setup();

  controller.sendText("hi");

  assert.deepEqual(player.calls[0], ["unlock"]);
});

test("replayReply_playsAndClearsTheBlockedError", () => {
  const { controller, player } = setup();
  controller.onPlaybackError(Object.assign(new Error("x"), { name: "NotAllowedError" }));

  controller.replayReply();

  assert.deepEqual(player.calls.at(-1), ["replay"]);
  assert.equal(controller.state.error, null);
});

test("replayReply_nothingToPlay_keepsTheError", () => {
  const { controller, player } = setup();
  player.replayable = false;
  controller.onPlaybackError(Object.assign(new Error("x"), { name: "NotAllowedError" }));

  controller.replayReply();

  assert.equal(controller.state.error.code, "playback_blocked");
});

const replyFinal = (turn) => ({ type: "reply.final", turn, seq: 1, payload: { text: "Done." } });

test("sendText_afterReplyFinal_startsTheNextTurnWithoutStop", () => {
  const { controller, transport } = setup();
  controller.sendText("first");
  controller.onServerMessage(replyFinal("t-1"));

  controller.sendText("second");

  assert.equal(transport.sent.at(-1).turn, "t-2");
  assert.equal(transport.sent.some((m) => m.type === "turn.abort"), false);
  assert.equal(controller.state.turn, "t-2");
});

test("tapMic_afterReplyFinal_startsAVoiceTurn", async () => {
  const { controller, mic } = setup();
  controller.sendText("first");
  controller.onServerMessage(replyFinal("t-1"));

  await controller.tapMic();

  assert.deepEqual(mic.calls, ["acquire", "record"]);
  assert.equal(controller.state.turn, "t-2");
});
