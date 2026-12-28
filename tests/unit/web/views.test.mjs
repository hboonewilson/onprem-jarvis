// The view model: every app state mapped onto the design's four voice states
// (docs/plans/completed/plan-ui-overhaul.md, "Every app state").

import assert from "node:assert/strict";
import { test } from "node:test";

import { initialState } from "../../../web/core/state.js";
import { viewModel } from "../../../web/views.js";

const ready = (extra = {}) => ({ ...initialState(), connection: "open", ready: true, ...extra });
const agent = (text, extra = {}) => ({ id: "t:agent", turn: "t", role: "agent", text, pending: false, interrupted: false, ...extra });
const blocked = { code: "playback_blocked", message: "Blocked.", retryable: true };

test("viewModel_connecting_isADimmedReadyWithEverythingDisabled", () => {
  const vm = viewModel(initialState());

  assert.equal(vm.mode, "ready");
  assert.equal(vm.dim, true);
  assert.equal(vm.label, "Connecting");
  assert.deepEqual(vm.connection, { text: "Connecting…", tone: "warn" });
  assert.equal(vm.main.disabled, true);
  assert.equal(vm.send.disabled, true);
  assert.equal(vm.end.disabled, true);
});

test("viewModel_reconnecting_saysSoAsAWarning", () => {
  const vm = viewModel({ ...initialState(), connection: "reconnecting" });

  assert.equal(vm.label, "Reconnecting");
  assert.deepEqual(vm.connection, { text: "Reconnecting…", tone: "warn" });
  assert.equal(vm.main.disabled, true);
});

test("viewModel_closed_asksForAReload", () => {
  const vm = viewModel({ ...initialState(), connection: "closed" });

  assert.equal(vm.connection.tone, "error");
  assert.match(vm.hint, /reload/i);
});

test("viewModel_openButBridgeNotReady_isStartingUp", () => {
  const vm = viewModel({ ...initialState(), connection: "open", ready: false });

  assert.equal(vm.label, "Starting up");
  assert.equal(vm.dim, true);
  assert.equal(vm.main.disabled, true);
});

test("viewModel_idle_isReadyToStartTalking", () => {
  const vm = viewModel(ready());

  assert.equal(vm.mode, "ready");
  assert.equal(vm.dim, false);
  assert.equal(vm.label, "Ready");
  assert.equal(vm.hint, "Tap the mic and start talking");
  assert.deepEqual(vm.main, { action: "talk", label: "Start talking", disabled: false });
  assert.deepEqual(vm.connection, { text: "Connected", tone: "ok" });
  assert.equal(vm.send.disabled, false);
  assert.equal(vm.end.disabled, false);
});

test("viewModel_idleWithMicMuted_cannotStartTalkingAndSaysWhy", () => {
  const vm = viewModel(ready({ micMuted: true }));

  assert.equal(vm.main.disabled, true);
  assert.match(vm.hint, /mic is muted/i);
});

test("viewModel_recording_isListeningWithDoneTalking", () => {
  const vm = viewModel(ready({ turn: "t", recording: true, phase: "receiving_audio" }));

  assert.equal(vm.mode, "listening");
  assert.equal(vm.label, "Listening");
  assert.equal(vm.hint, "Go ahead — I’m listening");
  assert.deepEqual(vm.main, { action: "send", label: "Done talking", disabled: false });
  assert.equal(vm.send.disabled, true);
});

test("viewModel_recordingWithMicMuted_saysTheMicIsMuted", () => {
  const vm = viewModel(ready({ turn: "t", recording: true, phase: "receiving_audio", micMuted: true }));

  assert.equal(vm.mode, "listening");
  assert.equal(vm.hint, "Your mic is muted");
  assert.equal(vm.main.disabled, false, "Done talking still sends what was heard");
});

for (const [phase, hint] of [
  ["receiving_audio", "Sending…"],
  ["transcribing", "Transcribing…"],
  ["agent_running", "Working on a reply"],
]) {
  test(`viewModel_${phase}_isThinkingWithInterrupt`, () => {
    const vm = viewModel(ready({ turn: "t", phase }));

    assert.equal(vm.mode, "thinking");
    assert.equal(vm.label, "Thinking");
    assert.equal(vm.hint, hint);
    assert.equal(vm.dots, true);
    assert.deepEqual(vm.main, { action: "interrupt", label: "Interrupt", disabled: false });
    assert.equal(vm.send.disabled, true);
  });
}

test("viewModel_agentUsingTools_saysSo", () => {
  const vm = viewModel(ready({ turn: "t", phase: "agent_running", label: "Using tools…" }));

  assert.equal(vm.mode, "thinking");
  assert.equal(vm.hint, "Using tools…");
});

test("viewModel_replyTextInAudioComing_isThinkingWithTheReplyAsCaption", () => {
  const vm = viewModel(ready({ turn: "t", phase: "synthesizing", answered: true, entries: [agent("It is noon.")] }));

  assert.equal(vm.mode, "thinking");
  assert.equal(vm.label, "Preparing voice");
  assert.equal(vm.caption, "It is noon.");
  assert.equal(vm.main.action, "interrupt");
  assert.equal(vm.send.disabled, false, "a typed message may supersede it");
});

test("viewModel_speaking_isSpeakingWithTheReplyAsCaption", () => {
  const vm = viewModel(ready({ speaking: true, entries: [agent("It is noon.")] }));

  assert.equal(vm.mode, "speaking");
  assert.equal(vm.label, "Speaking");
  assert.equal(vm.hint, "Tap to interrupt anytime");
  assert.equal(vm.caption, "It is noon.");
  assert.deepEqual(vm.main, { action: "interrupt", label: "Interrupt", disabled: false });
  assert.equal(vm.send.disabled, false);
});

test("viewModel_speakingWhileTheTurnStillEnds_isStillSpeaking", () => {
  const vm = viewModel(ready({ turn: "t", phase: "synthesizing", answered: true, speaking: true }));

  assert.equal(vm.mode, "speaking");
});

test("viewModel_playbackBlocked_offersPlayReply", () => {
  const vm = viewModel(ready({ error: blocked, entries: [agent("It is noon.")] }));

  assert.equal(vm.mode, "speaking");
  assert.equal(vm.label, "Reply ready");
  assert.deepEqual(vm.main, { action: "replay", label: "Play reply", disabled: false });
  assert.equal(vm.caption, "It is noon.");
  assert.equal(vm.error, null, "Play reply replaces the error line");
});

test("viewModel_error_isShownWithTheReadyState", () => {
  const vm = viewModel(ready({ error: { code: "stt_failed", message: "Could not transcribe.", retryable: true } }));

  assert.equal(vm.mode, "ready");
  assert.deepEqual(vm.error, { text: "Could not transcribe.", retryable: true });
  assert.equal(vm.main.action, "talk");
});

test("viewModel_noError_hasNullError", () => {
  assert.equal(viewModel(ready()).error, null);
});

test("viewModel_captionIsTheLatestAgentEntry", () => {
  const entries = [agent("Old.", { id: "a", turn: "a" }), { id: "b:user", turn: "b", role: "user", text: "q" }, agent("New.", { id: "b", turn: "b" })];

  assert.equal(viewModel(ready({ speaking: true, entries })).caption, "New.");
  assert.equal(viewModel(ready({ entries })).caption, null, "no caption when nothing is said");
});

test("viewModel_micMute_labelsWhatTheButtonWillDo", () => {
  assert.deepEqual(viewModel(ready()).micMute, { pressed: false, label: "Mute microphone" });
  assert.deepEqual(viewModel(ready({ micMuted: true })).micMute, { pressed: true, label: "Unmute microphone" });
});

test("viewModel_volume_slider_carriesItsValue", () => {
  assert.deepEqual(viewModel(ready({ volume: 40 })).volume, { control: "slider", value: 40, on: true, label: "Agent volume" });
});

test("viewModel_volume_toggleWhereTheDeviceIgnoresVolume_saysVoiceOnOrOff", () => {
  const on = viewModel(ready({ volumeControl: "toggle", volume: 100 })).volume;
  const off = viewModel(ready({ volumeControl: "toggle", volume: 0 })).volume;

  assert.deepEqual([on.control, on.on, on.label], ["toggle", true, "Voice on"]);
  assert.deepEqual([off.on, off.label], [false, "Voice off"]);
});

test("viewModel_transcript_panelAndSheet", () => {
  assert.deepEqual(viewModel(ready()).transcript, { hidden: false, sheetOpen: false, toggleLabel: "Hide transcript" });
  assert.equal(viewModel(ready({ transcriptHidden: true })).transcript.toggleLabel, "Show transcript");
  assert.equal(viewModel(ready({ sheetOpen: true })).transcript.sheetOpen, true);
});

test("viewModel_entries_carryWhoTextAndNote", () => {
  const entries = [
    { id: "t:user", turn: "t", role: "user", text: "hi", pending: false, interrupted: false },
    { id: "t:agent", turn: "t", role: "agent", text: "Hel", pending: true, interrupted: false },
    { id: "u:agent", turn: "u", role: "agent", text: "x", pending: false, interrupted: true },
  ];

  const vm = viewModel(ready({ entries }));

  assert.deepEqual(
    vm.entries.map((e) => [e.id, e.role, e.who, e.text, e.note]),
    [
      ["t:user", "user", "You", "hi", null],
      ["t:agent", "agent", "Jarvis", "Hel", "typing…"],
      ["u:agent", "agent", "Jarvis", "x", "interrupted"],
    ],
  );
});

test("viewModel_speakingWithCaptions_showsTheSegmentBeingSpoken", () => {
  const captions = { turn: "t", texts: ["It is noon.", "Lunch is at one."] };

  const vm = viewModel(ready({ speaking: true, playingSegment: 1, captions, entries: [agent("It is noon. Lunch is at one.")] }));

  assert.equal(vm.caption, "Lunch is at one.");
});

test("viewModel_speakingWithoutThatSegmentsText_fallsBackToTheReply", () => {
  const vm = viewModel(ready({ speaking: true, playingSegment: 3, captions: { turn: "t", texts: ["A."] }, entries: [agent("Whole.")] }));

  assert.equal(vm.caption, "Whole.");
});


test("viewModel_namesTheAssistantAfterItsBridge", () => {
  const named = { ...initialState(), name: "Relay" };
  const vm = viewModel({
    ...named,
    connection: "open",
    ready: true,
    entries: [agent("Hi.")],
  });

  assert.equal(viewModel(named).hint, "Connecting to Relay…");
  assert.equal(viewModel({ ...named, connection: "open" }).hint, "Relay is getting ready…");
  assert.equal(vm.entries[0].who, "Relay");
});
