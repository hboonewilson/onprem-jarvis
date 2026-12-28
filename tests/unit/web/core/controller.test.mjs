import assert from "node:assert/strict";
import { test } from "node:test";

import { MicError } from "../../../../web/core/mic.js";
import { appRig as setup } from "./controller_rig.mjs";

test("tapMic_whenReady_acquiresBeforeSendingTurnBegin", async () => {
  const { controller, transport, mic } = setup();

  await controller.tapMic();

  assert.deepEqual(mic.calls, ["acquire", "record"]);
  assert.deepEqual(transport.sent[0], { type: "turn.begin", payload: { mode: "voice" }, turn: "t-1" });
  assert.equal(controller.state.recording, true);
});

test("tapMic_startsPlayerForTheNewTurn", async () => {
  const { controller, player } = setup();

  await controller.tapMic();

  assert.ok(player.calls.some((c) => c[0] === "beginTurn" && c[1] === "t-1"));
});

test("tapMic_permissionDenied_sendsNothingAndShowsError", async () => {
  const { controller, transport, mic } = setup();
  mic.acquireError = new MicError("mic_denied", "Microphone permission was denied.");

  await controller.tapMic();

  assert.equal(transport.sent.length, 0);
  assert.equal(controller.state.error.code, "mic_denied");
  assert.equal(controller.state.turn, null);
});

test("tapMic_whileRecording_sendsTheRecordingWithFinalChunk", async () => {
  const { controller, transport } = setup();
  await controller.tapMic();

  await controller.tapMic();

  assert.equal(controller.state.recording, false);
  assert.deepEqual(transport.audio.at(-1).header, { turn: "t-1", seq: 0, final: true, mime: "audio/mp4" });
});

test("tapMic_whileRecording_logsTheSendTapWithItsTurnBeforeTheMicStops", async () => {
  const { controller, mic, log } = setup();
  await controller.tapMic();

  const stopping = controller.tapMic();
  const [tapped] = log.named("web.app.recording.stop_tapped");
  await stopping;

  assert.deepEqual(tapped.fields, { turn: "t-1" });
  assert.equal(mic.calls.at(-1), "stop");
});

test("tapMic_whileNotReady_neitherOpensMicNorStartsTurn", async () => {
  const { controller, mic, transport } = setup();
  controller.onConnection("reconnecting");

  await controller.tapMic();

  assert.equal(mic.calls.includes("acquire"), false);
  assert.equal(transport.sent.length, 0);
});

test("tapMic_whileTurnInFlightAndNotRecording_doesNothing", async () => {
  const { controller, mic } = setup();
  controller.sendText("hi");

  await controller.tapMic();

  assert.deepEqual(mic.calls, []);
});

test("tapMic_doubleTapDuringAcquire_startsOnlyOneTurn", async () => {
  const { controller, transport } = setup();

  await Promise.all([controller.tapMic(), controller.tapMic()]);

  assert.equal(transport.sent.filter((m) => m.type === "turn.begin").length, 1);
});

test("tapMic_turnBeginNotSent_cancelsMicAndShowsError", async () => {
  const { controller, transport, mic } = setup();
  transport.open = false;

  await controller.tapMic();

  assert.ok(mic.calls.includes("cancel"));
  assert.equal(controller.state.turn, null);
  assert.equal(controller.state.error.code, "send_failed");
});

test("sendText_whenReady_sendsTextTurnBegin", () => {
  const { controller, transport } = setup();

  controller.sendText("  what time is it  ");

  assert.deepEqual(transport.sent[0], {
    type: "turn.begin",
    payload: { mode: "text", text: "what time is it" },
    turn: "t-1",
  });
  assert.equal(controller.state.entries[0].text, "what time is it");
});

test("sendText_blank_sendsNothing", () => {
  const { controller, transport } = setup();

  controller.sendText("   ");

  assert.equal(transport.sent.length, 0);
});

test("abort_midTurn_sendsTurnAbortAndStopsLocalWork", async () => {
  const { controller, transport, mic, player } = setup();
  await controller.tapMic();

  await controller.abort();

  assert.deepEqual(transport.sent.at(-1), { type: "turn.abort", payload: {}, turn: "t-1" });
  assert.ok(mic.calls.includes("cancel"));
  assert.deepEqual(player.calls.at(-1), ["stop"]);
  assert.equal(controller.state.turn, null);
});

test("abort_whenIdle_sendsNothing", async () => {
  const { controller, transport } = setup();

  await controller.abort();

  assert.equal(transport.sent.length, 0);
});

test("toggleMicMute_mutesTheMicAndNeverTouchesTheSocket", () => {
  const { controller, transport, mic } = setup();

  controller.toggleMicMute();

  assert.equal(mic.muted, true);
  assert.equal(controller.state.micMuted, true);
  assert.equal(transport.sent.length, 0);
});

test("setVolume_fromTheSliderString_setsThePlayerVolume", () => {
  const { controller, player } = setup();

  controller.setVolume("40");

  assert.equal(player.volume, 40);
  assert.equal(controller.state.volume, 40);
});

test("toggleVoice_switchesBetweenSilentAndFullVolume", () => {
  const { controller, player } = setup();

  controller.toggleVoice();
  assert.equal(player.volume, 0);
  controller.toggleVoice();
  assert.equal(player.volume, 100);
});

test("onSegment_recordsWhichSegmentIsBeingSpoken", () => {
  const { controller } = setup();

  controller.onSegment(1);

  assert.equal(controller.state.playingSegment, 1);
});

test("onSpeaking_recordsThatTheReplyIsBeingSpoken", () => {
  const { controller } = setup();

  controller.onSpeaking(true);

  assert.equal(controller.state.speaking, true);
});

test("onAudio_forwardsChunksToPlayer", () => {
  const { controller, player } = setup();

  controller.onAudio({ turn: "t-1", seq: 4, final: false }, new Uint8Array());

  assert.deepEqual(player.calls.at(-1), ["accept", 4]);
});

test("onConnection_lostWhileRecording_cancelsMicAndStopsPlayer", async () => {
  const { controller, mic, player } = setup();
  await controller.tapMic();

  controller.onConnection("reconnecting");

  assert.ok(mic.calls.includes("cancel"));
  assert.deepEqual(player.calls.at(-1), ["stop"]);
  assert.equal(controller.state.error.code, "connection_lost");
});

test("onConnection_recoveredAfterDrop_allowsANewTurnWithoutReload", async () => {
  const { controller, transport } = setup();
  controller.sendText("first");
  controller.onConnection("reconnecting");

  controller.onConnection("open");
  controller.onServerMessage({ type: "hello.ack", turn: null, seq: null, payload: { ready: true } });
  controller.sendText("second");

  assert.equal(transport.sent.at(-1).turn, "t-2");
  assert.equal(controller.state.turn, "t-2");
});

test("onServerMessage_errorWhileRecording_cancelsMic", async () => {
  const { controller, mic } = setup();
  await controller.tapMic();

  controller.onServerMessage({
    type: "error",
    turn: "t-1",
    seq: null,
    payload: { code: "busy", message: "Busy.", retryable: true },
  });

  assert.ok(mic.calls.includes("cancel"));
});

test("dispatch_notifiesOnStateEveryChange", () => {
  const { controller, states } = setup();
  const before = states.length;

  controller.toggleMicMute();

  assert.equal(states.length, before + 1);
});

test("tapMic_turnStarted_reportsHowOftenThePageWasHiddenSinceLoad", async () => {
  const { controller, page, log } = setup();
  page.hides = 2;

  await controller.tapMic();

  assert.equal(log.named("web.app.turn.started")[0].fields.hides, 2);
});

async function stalledRecording() {
  const rig = setup();
  rig.mic.stalled = true;
  await rig.controller.tapMic();
  await rig.controller.tapMic();
  return rig;
}

test("tapMic_stalledRecording_abortsTheTurnInsteadOfSendingTheFinalChunk", async () => {
  const { transport } = await stalledRecording();

  assert.equal(transport.audio.filter((a) => a.header.final).length, 0);
  assert.equal(transport.sent.at(-1).type, "turn.abort");
});

test("tapMic_stalledRecording_showsMicStalledAndLogsAWarning", async () => {
  const { controller, log } = await stalledRecording();

  assert.equal(controller.state.error.code, "mic_stalled");
  assert.equal(controller.state.turn, null);
  assert.equal(log.named("web.app.recording.stalled")[0].level, "warn");
});

test("restore_savedPage_appliesVolumeMicMuteAndTheReplyHeard", () => {
  const { controller, player, mic } = setup();

  controller.restore({ volume: 30, micMuted: true, heardTurn: "t-1" });

  assert.equal(player.volume, 30);
  assert.equal(mic.muted, true);
  assert.equal(controller.state.heardTurn, "t-1");
});

test("useName_namesTheAssistantAfterTheBridge", () => {
  const { controller } = setup();

  controller.useName("Relay");

  assert.equal(controller.state.name, "Relay");
});

// Telling a listener to "try again" is wrong where the host simply cannot
// record: Obsidian's iOS webview delivered nothing on every attempt for a
// whole afternoon (docs/tech-debt.md, 2026-11-29).
test("tapMic_stallingRepeatedly_stopsTellingTheListenerToRetry", async () => {
  const rig = setup();
  rig.mic.stalled = true;
  for (let i = 0; i < 3; i += 1) {
    await rig.controller.tapMic();
    await rig.controller.tapMic();
  }

  assert.equal(rig.controller.state.error.code, "mic_dead");
  assert.equal(rig.controller.state.error.retryable, false);
});

test("tapMic_oneStall_stillAsksTheListenerToTryAgain", async () => {
  const { controller } = await stalledRecording();

  assert.equal(controller.state.error.code, "mic_stalled");
  assert.equal(controller.state.error.retryable, true);
});

test("tapMic_aGoodRecordingBetweenStalls_forgetsTheEarlierOnes", async () => {
  const rig = setup();
  const stall = async () => {
    rig.mic.stalled = true;
    await rig.controller.tapMic();
    await rig.controller.tapMic();
  };
  await stall();
  await stall();
  rig.mic.stalled = false;
  await rig.controller.tapMic();
  await rig.controller.tapMic();
  await rig.controller.abort();

  await stall();
  await stall();

  assert.equal(rig.controller.state.error.code, "mic_stalled", "four stalls, but a good one broke the run");
});

// Playback and capture share one audio session on iOS. Inside a WKWebView the
// host app owns it, so a moment of silence played to satisfy the autoplay rule
// can hand the recorder a live, empty track
// (docs/plans/completed/plan-audio-session-contention.md).

test("tapMic_theTalkTap_startsNoPlaybackDuringCapture", async () => {
  const { controller, player } = setup();

  await controller.tapMic();

  assert.ok(!player.calls.some((c) => c[0] === "unlock"), "playback would take the audio session from the mic");
});

test("tapMain_theTalkTap_startsNoPlaybackDuringCapture", async () => {
  const { controller, player } = setup();

  await controller.tapMain();

  assert.equal(controller.state.recording, true);
  assert.ok(!player.calls.some((c) => c[0] === "unlock"));
});

test("tapMic_theSendTap_unlocksPlaybackBeforeTheMicStops", async () => {
  const { controller, order } = setup();
  await controller.tapMic();

  await controller.tapMic();

  // Synchronously inside the tap: WebKit grants playback only in the gesture's
  // own task, so the unlock cannot wait for the mic to flush.
  assert.deepEqual(order, ["player.unlock", "mic.stop"]);
});

test("tapMic_awholeVoiceTurn_unlocksPlaybackExactlyOnce", async () => {
  const { controller, player } = setup();

  await controller.tapMain();
  await controller.tapMain();

  const unlocks = player.calls.filter((c) => c[0] === "unlock");
  assert.equal(unlocks.length, 1, "a second play() aborts the first, which logged as AbortError");
});

test("sendText_atypedTurn_stillUnlocksPlayback", () => {
  const { controller, player } = setup();

  controller.sendText("hello");

  assert.ok(player.calls.some((c) => c[0] === "unlock"), "a typed turn captures nothing, so it keeps the unlock");
});

// Protocol v12 made the bridge newer than any plug-in already on a phone. The
// page reloads itself and gets the new bundle; a plug-in cannot reload its
// host, so it must be told to update (docs/design/design-client-protocol.md).

test("bridgeSpeaksAnotherVersion_raisesANonRetryableError", () => {
  const { controller } = setup();

  controller.bridgeSpeaksAnotherVersion(12);

  assert.equal(controller.state.error.code, "version_stale");
  assert.equal(controller.state.error.retryable, false, "no amount of retrying changes a version");
});

test("bridgeSpeaksAnotherVersion_logsAWarning", () => {
  const { controller, log } = setup();

  controller.bridgeSpeaksAnotherVersion(12);

  assert.equal(log.named("web.app.version.stale").length, 1);
});
