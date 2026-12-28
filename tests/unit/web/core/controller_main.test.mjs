// Controller: the design's one main button (talk, send, interrupt, play reply).

import assert from "node:assert/strict";
import { test } from "node:test";

import { appRig as setup } from "./controller_rig.mjs";

const begins = (transport) => transport.sent.filter((m) => m.type === "turn.begin");

test("tapMain_ready_startsAVoiceTurn", async () => {
  const { controller, transport, mic } = setup();

  await controller.tapMain();

  assert.deepEqual(mic.calls, ["acquire", "record"]);
  assert.deepEqual(begins(transport).map((m) => [m.turn, m.payload.mode]), [["t-1", "voice"]]);
});

test("tapMain_listening_sendsTheRecording", async () => {
  const { controller, transport } = setup();
  await controller.tapMain();

  await controller.tapMain();

  assert.equal(transport.audio.at(-1).header.final, true);
  assert.equal(controller.state.recording, false);
});

test("tapMain_thinking_abortsTheTurnAndStartsListeningInTheSameTap", async () => {
  const { controller, transport, player, mic } = setup();
  controller.sendText("what time is it");

  await controller.tapMain();

  const abort = transport.sent.find((m) => m.type === "turn.abort");
  assert.equal(abort.turn, "t-1");
  assert.deepEqual(begins(transport).map((m) => m.turn), ["t-1", "t-2"]);
  assert.ok(player.calls.some(([call]) => call === "stop"));
  assert.equal(mic.calls.at(-1), "record");
  assert.equal(controller.state.recording, true);
});

test("tapMain_speaking_stopsTheVoiceAndStartsListening", async () => {
  const { controller, transport, player } = setup();
  controller.onSpeaking(true);

  await controller.tapMain();

  assert.ok(player.calls.some(([call]) => call === "stop"));
  assert.equal(controller.state.speaking, false);
  assert.equal(transport.sent.some((m) => m.type === "turn.abort"), false, "no turn was in flight");
  assert.deepEqual(begins(transport).map((m) => m.turn), ["t-1"]);
});

// The unlock must still run synchronously inside the gesture — WebKit grants
// playback only in the gesture's own task — but it moved to the tap that sends
// (docs/plans/completed/plan-audio-session-contention.md).
test("tapMain_theSendTap_unlocksAudioBeforeItsFirstAwait", async () => {
  const { controller, player } = setup();
  await controller.tapMain();
  player.calls.length = 0;

  void controller.tapMain();

  assert.deepEqual(player.calls[0], ["unlock"]);
});

test("tapMain_playbackBlocked_playsTheReply", () => {
  const { controller, player } = setup();
  controller.onPlaybackError(Object.assign(new Error("x"), { name: "NotAllowedError" }));

  void controller.tapMain();

  assert.deepEqual(player.calls.at(-1), ["replay"]);
  assert.equal(controller.state.error, null);
});

test("tapMain_micMutedWhileReady_doesNothing", async () => {
  const { controller, mic } = setup();
  controller.toggleMicMute();

  await controller.tapMain();

  assert.deepEqual(mic.calls, []);
});

test("tapMain_notConnected_doesNothing", async () => {
  const { controller, mic } = setup();
  controller.onConnection("reconnecting");
  mic.calls.length = 0; // losing the connection itself cancels the mic

  await controller.tapMain();

  assert.deepEqual(mic.calls, []);
});

test("endSession_asksForAFreshConversationClearsThePageAndStopsAnythingInFlight", async () => {
  const { controller, transport, player } = setup();
  controller.sendText("what time is it");
  controller.onSpeaking(true);

  await controller.endSession();

  assert.equal(transport.sent.at(-1).type, "session.new");
  assert.ok(player.calls.some(([call]) => call === "stop"));
  assert.deepEqual([controller.state.turn, controller.state.entries, controller.state.speaking], [null, [], false]);
});

test("endSession_whenIdle_stillStartsAFreshConversation", async () => {
  const { controller, transport } = setup();

  await controller.endSession();

  assert.deepEqual(transport.sent.map((m) => m.type), ["session.new"]);
});

test("useVolumeToggle_switchesTheVolumeControlToOnOff", () => {
  const { controller } = setup();

  controller.useVolumeToggle();

  assert.equal(controller.state.volumeControl, "toggle");
});

test("tapMain_preparingAfterFinal_abortsSynthesisAndDiscardsBufferedAudio", async () => {
  const { controller, transport, player } = setup();
  controller.sendText("a reply that needs time to synthesize");
  controller.onServerMessage({ type: "reply.final", turn: "t-1", payload: { text: "A complete answer." } });
  assert.equal(controller.state.answered, true);
  await controller.tapMain();
  assert.equal(transport.sent.filter((m) => m.type === "turn.abort").length, 1);
  assert.equal(transport.sent.find((m) => m.type === "turn.abort").turn, "t-1");
  assert.ok(player.calls.some(([call]) => call === "stop"));
  assert.equal(controller.state.turn, "t-2");
});
