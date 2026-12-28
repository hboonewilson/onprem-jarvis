import assert from "node:assert/strict";
import { test } from "node:test";

import { initialState, reduce } from "../../../../web/core/state.js";

const server = (type, payload, turn = null) => ({ type: "server.message", message: { type, turn, seq: null, payload } });

function readyState() {
  let state = reduce(initialState(), { type: "connection.changed", status: "open" });
  state = reduce(state, server("hello.ack", { ready: true }));
  return state;
}

function inVoiceTurn(turn = "t-1") {
  return reduce(readyState(), { type: "turn.started", turn, mode: "voice" });
}

function inTextTurn(turn = "t-1", text = "hello") {
  return reduce(readyState(), { type: "turn.started", turn, mode: "text", text });
}

test("initialState_isConnectingNotReadyIdleSilentAtFullVolume", () => {
  const state = initialState();

  assert.equal(state.connection, "connecting");
  assert.equal(state.ready, false);
  assert.equal(state.phase, "idle");
  assert.equal(state.turn, null);
  assert.equal(state.speaking, false);
  assert.equal(state.micMuted, false);
  assert.equal(state.volume, 100);
  assert.equal(state.volumeControl, "slider");
  assert.equal(state.transcriptHidden, false);
  assert.equal(state.sheetOpen, false);
});

test("connectionOpen_withoutHelloAck_isNotYetReady", () => {
  const state = reduce(initialState(), { type: "connection.changed", status: "open" });

  assert.equal(state.connection, "open");
  assert.equal(state.ready, false);
});

test("helloAck_ready_marksReady", () => {
  assert.equal(readyState().ready, true);
});

test("helloAck_notReady_staysNotReady", () => {
  const state = reduce(initialState(), server("hello.ack", { ready: false }));

  assert.equal(state.ready, false);
});

test("reduce_doesNotMutateThePreviousState", () => {
  const before = readyState();
  const snapshot = structuredClone(before);

  reduce(before, { type: "turn.started", turn: "t", mode: "text", text: "x" });

  assert.deepEqual(before, snapshot);
});

test("voiceTurnStarted_setsTurnRecordingAndReceivingAudio", () => {
  const state = inVoiceTurn();

  assert.equal(state.turn, "t-1");
  assert.equal(state.recording, true);
  assert.equal(state.phase, "receiving_audio");
});

test("textTurnStarted_addsUserEntryImmediately", () => {
  const state = inTextTurn("t-1", "what time is it");

  assert.deepEqual(
    state.entries.map((e) => [e.role, e.text]),
    [["user", "what time is it"]],
  );
  assert.equal(state.recording, false);
});

test("turnStarted_clearsAPreviousError", () => {
  let state = reduce(readyState(), { type: "error.raised", error: { code: "x", message: "m", retryable: true } });

  state = reduce(state, { type: "turn.started", turn: "t", mode: "voice" });

  assert.equal(state.error, null);
});

test("recordingFinished_stopsRecordingButKeepsTurn", () => {
  const state = reduce(inVoiceTurn(), { type: "recording.finished" });

  assert.equal(state.recording, false);
  assert.equal(state.turn, "t-1");
});

test("status_forCurrentTurn_setsPhaseAndLabel", () => {
  const state = reduce(inVoiceTurn(), server("status", { phase: "transcribing", label: "Transcribing" }, "t-1"));

  assert.equal(state.phase, "transcribing");
  assert.equal(state.label, "Transcribing");
});

test("statusIdle_forCurrentTurn_endsTheTurn", () => {
  const state = reduce(inTextTurn(), server("status", { phase: "idle", label: "" }, "t-1"));

  assert.equal(state.turn, null);
  assert.equal(state.phase, "idle");
});

test("message_forStaleTurn_isIgnored", () => {
  const before = inVoiceTurn("t-2");

  const after = reduce(before, server("transcript", { text: "old" }, "t-1"));

  assert.equal(after, before);
});

test("transcript_addsUserEntryForTheTurn", () => {
  const state = reduce(inVoiceTurn(), server("transcript", { text: "turn on the lights" }, "t-1"));

  assert.deepEqual(
    state.entries.map((e) => [e.role, e.turn, e.text]),
    [["user", "t-1", "turn on the lights"]],
  );
});

test("replyDeltas_accumulateIntoOnePendingAgentEntry", () => {
  let state = reduce(inTextTurn(), server("reply.delta", { text: "Hel" }, "t-1"));
  state = reduce(state, server("reply.delta", { text: "lo" }, "t-1"));

  const agent = state.entries.filter((e) => e.role === "agent");
  assert.equal(agent.length, 1);
  assert.equal(agent[0].text, "Hello");
  assert.equal(agent[0].pending, true);
});

test("replyFinal_replacesDeltasWithAuthoritativeTextAndSettles", () => {
  let state = reduce(inTextTurn(), server("reply.delta", { text: "Hel" }, "t-1"));
  state = reduce(state, server("reply.final", { text: "Hello there." }, "t-1"));

  const agent = state.entries.find((e) => e.role === "agent");
  assert.equal(agent.text, "Hello there.");
  assert.equal(agent.pending, false);
});

test("replyFinal_withoutDeltas_createsTheAgentEntry", () => {
  const state = reduce(inTextTurn(), server("reply.final", { text: "Done." }, "t-1"));

  assert.equal(state.entries.at(-1).text, "Done.");
});

test("error_forCurrentTurn_endsTurnAndRecordsError", () => {
  const error = { code: "stt_failed", message: "Could not transcribe.", retryable: true };

  const state = reduce(inVoiceTurn(), server("error", error, "t-1"));

  assert.equal(state.turn, null);
  assert.equal(state.recording, false);
  assert.equal(state.phase, "idle");
  assert.deepEqual(state.error, error);
});

test("error_withoutTurn_isShownAndEndsAnyInFlightTurn", () => {
  const state = reduce(inTextTurn(), server("error", { code: "busy", message: "Busy." }));

  assert.equal(state.error.code, "busy");
  assert.equal(state.turn, null);
});

test("connectionLost_midTurn_abandonsTurnWithRetryableError", () => {
  let state = reduce(inTextTurn(), server("reply.delta", { text: "par" }, "t-1"));

  state = reduce(state, { type: "connection.changed", status: "reconnecting" });

  assert.equal(state.turn, null);
  assert.equal(state.ready, false);
  assert.equal(state.phase, "idle");
  assert.equal(state.error.code, "connection_lost");
  assert.equal(state.error.retryable, true);
  assert.equal(state.entries.at(-1).interrupted, true);
  assert.equal(state.entries.at(-1).pending, false);
});

test("connectionLost_whenIdle_setsNoError", () => {
  const state = reduce(readyState(), { type: "connection.changed", status: "reconnecting" });

  assert.equal(state.error, null);
  assert.equal(state.connection, "reconnecting");
});

test("reconnect_thenHelloAck_isReadyAgainAndKeepsTranscript", () => {
  let state = reduce(inTextTurn(), { type: "connection.changed", status: "reconnecting" });
  state = reduce(state, { type: "connection.changed", status: "open" });

  state = reduce(state, server("hello.ack", { ready: true }));

  assert.equal(state.ready, true);
  assert.equal(state.entries.length, 1);
});

test("turnAborted_endsTurnAndMarksPendingReplyInterrupted", () => {
  let state = reduce(inTextTurn(), server("reply.delta", { text: "x" }, "t-1"));

  state = reduce(state, { type: "turn.aborted" });

  assert.equal(state.turn, null);
  assert.equal(state.phase, "idle");
  assert.equal(state.entries.at(-1).interrupted, true);
});

test("micMuteToggled_flipsTheMicAndLeavesConnectionAlone", () => {
  const after = reduce(readyState(), { type: "mic.mute.toggled" });

  assert.equal(after.micMuted, true);
  assert.equal(after.connection, "open");
  assert.equal(reduce(after, { type: "mic.mute.toggled" }).micMuted, false);
});

test("playbackChanged_tracksWhetherTheReplyIsBeingSpoken", () => {
  const speaking = reduce(readyState(), { type: "playback.changed", speaking: true });

  assert.equal(speaking.speaking, true);
  assert.equal(reduce(speaking, { type: "playback.changed", speaking: false }).speaking, false);
});

test("playbackChanged_outlivesTheTurn", () => {
  let state = reduce(inTextTurn(), { type: "playback.changed", speaking: true });

  state = reduce(state, server("status", { phase: "idle", label: "" }, "t-1"));

  assert.equal(state.turn, null);
  assert.equal(state.speaking, true);
});

test("volumeChanged_isAWholeNumberFromZeroToAHundred", () => {
  const set = (volume) => reduce(readyState(), { type: "volume.changed", volume }).volume;

  assert.equal(set(42.6), 43);
  assert.equal(set(-5), 0);
  assert.equal(set(250), 100);
  assert.equal(set("abc"), 100, "anything else keeps the volume");
});

test("volumeControl_switchesToAToggleWhereTheDeviceIgnoresVolume", () => {
  assert.equal(reduce(readyState(), { type: "volume.control", control: "toggle" }).volumeControl, "toggle");
});

test("transcriptToggled_hidesAndShowsThePanel", () => {
  const hidden = reduce(readyState(), { type: "transcript.toggled" });

  assert.equal(hidden.transcriptHidden, true);
  assert.equal(reduce(hidden, { type: "transcript.toggled" }).transcriptHidden, false);
});

test("sheetToggled_opensAndClosesThePhoneTranscript", () => {
  const open = reduce(readyState(), { type: "sheet.toggled" });

  assert.equal(open.sheetOpen, true);
  assert.equal(reduce(open, { type: "sheet.toggled" }).sheetOpen, false);
});

test("sessionEnded_clearsTheConversationButKeepsConnectionAndSettings", () => {
  let state = reduce(inTextTurn(), { type: "playback.changed", speaking: true });
  state = reduce(state, { type: "volume.changed", volume: 30 });
  state = reduce(state, { type: "error.raised", error: { code: "x", message: "m", retryable: true } });

  const after = reduce(state, { type: "session.ended" });

  assert.deepEqual([after.turn, after.entries, after.error, after.speaking], [null, [], null, false]);
  assert.equal(after.phase, "idle");
  assert.equal(after.connection, "open");
  assert.equal(after.volume, 30);
});

test("errorRaised_setsLocalError", () => {
  const error = { code: "mic_denied", message: "Microphone permission was denied.", retryable: true };

  assert.deepEqual(reduce(readyState(), { type: "error.raised", error }).error, error);
});

test("unknownAction_throws", () => {
  assert.throws(() => reduce(initialState(), { type: "nope" }), /nope/);
});

test("replyFinal_marksTheTurnAnsweredButKeepsItOpen", () => {
  const state = reduce(inTextTurn(), server("reply.final", { text: "Done." }, "t-1"));

  assert.equal(state.answered, true);
  assert.equal(state.turn, "t-1");
});

test("turnStarted_afterAnAnsweredTurn_isNotAnswered", () => {
  const answered = reduce(inTextTurn(), server("reply.final", { text: "Done." }, "t-1"));

  const state = reduce(answered, { type: "turn.started", turn: "t-2", mode: "voice" });

  assert.equal(state.answered, false);
});

test("statusIdle_afterAnswer_clearsAnswered", () => {
  const answered = reduce(inTextTurn(), server("reply.final", { text: "Done." }, "t-1"));

  const state = reduce(answered, server("status", { phase: "idle", label: "" }, "t-1"));

  assert.equal(state.answered, false);
});

test("errorCleared_removesTheError", () => {
  const failed = reduce(readyState(), { type: "error.raised", error: { code: "x", message: "X." } });

  assert.equal(reduce(failed, { type: "error.cleared" }).error, null);
});

test("helloAck_readyAfterNotReady_enablesWithoutReload", () => {
  let state = reduce(initialState(), { type: "connection.changed", status: "open" });
  state = reduce(state, server("hello.ack", { ready: false }));

  state = reduce(state, server("hello.ack", { ready: true }));

  assert.equal(state.ready, true);
});

test("reduce_savedRestored_bringsBackTheSettingsButNoTranscript", () => {
  const state = reduce(initialState(), { type: "saved.restored", volume: 30, micMuted: true, heardTurn: "t-1" });

  assert.equal(state.volume, 30);
  assert.equal(state.micMuted, true);
  assert.equal(state.heardTurn, "t-1");
  assert.deepEqual(state.entries, []);
});

test("replySegment_keepsEachSegmentsTextForTheTurn", () => {
  let state = reduce(inTextTurn(), server("reply.segment", { segment: 1, text: "Second." }, "t-1"));
  state = reduce(state, server("reply.segment", { segment: 0, text: "First." }, "t-1"));

  assert.deepEqual(state.captions, { turn: "t-1", texts: ["First.", "Second."] });
});

test("replySegment_forAnotherTurn_isIgnored", () => {
  const state = reduce(inTextTurn(), server("reply.segment", { segment: 0, text: "Old." }, "t-0"));

  assert.deepEqual(state.captions, { turn: null, texts: [] });
});

test("captions_outliveTheTurnAndAreReplacedByTheNextOne", () => {
  let state = reduce(inTextTurn("t-1"), server("reply.segment", { segment: 0, text: "First." }, "t-1"));
  state = reduce(state, server("status", { phase: "idle", label: "" }, "t-1"));
  assert.deepEqual(state.captions.texts, ["First."]);

  state = reduce(state, { type: "turn.started", turn: "t-2", mode: "voice" });

  assert.deepEqual(state.captions, { turn: null, texts: [] });
});

test("playbackSegment_recordsWhichSegmentIsBeingSpoken", () => {
  const state = reduce(readyState(), { type: "playback.segment", segment: 2 });

  assert.equal(state.playingSegment, 2);
  assert.equal(reduce(state, { type: "playback.changed", speaking: false }).playingSegment, null);
});


test("reduce_pageNamed_namesTheAssistant_defaultingToJarvis", () => {
  assert.equal(initialState().name, "Jarvis");
  assert.equal(reduce(initialState(), { type: "page.named", name: " Relay-Host " }).name, "Relay-Host");
  assert.equal(reduce(initialState(), { type: "page.named", name: "" }).name, "Jarvis");
});
