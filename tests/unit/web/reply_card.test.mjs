// The reply card: the latest reply's audio, played again from the bridge
// (docs/plans/completed/plan-persistent-turns.md, slice 2). Big for a reply this
// page never played, a small Replay button otherwise.

import assert from "node:assert/strict";
import { test } from "node:test";

import { initialState, reduce } from "../../../web/core/state.js";
import { viewModel } from "../../../web/views.js";
import { appRig } from "./core/controller_rig.mjs";

const server = (type, payload, turn = null) => ({ type: "server.message", message: { type, turn, seq: null, payload } });

function ready() {
  const state = reduce(initialState(), { type: "connection.changed", status: "open" });
  return reduce(state, server("hello.ack", { ready: true }));
}

const LONG = "It is noon in Lisbon, and the forecast says sun all afternoon with a light breeze off the river, cooling towards evening, so a jacket is worth bringing.";

/** A typed turn this page started, answered and spoken: segment 0, then idle. */
function spokenTurn({ played = true } = {}) {
  let state = reduce(ready(), { type: "turn.started", turn: "t-1", mode: "text", text: "weather?" });
  state = reduce(state, server("reply.final", { text: LONG }, "t-1"));
  state = reduce(state, server("reply.segment", { segment: 0, text: "It is noon." }, "t-1"));
  if (played) {
    state = reduce(state, { type: "playback.changed", speaking: true, turn: "t-1" });
    state = reduce(state, { type: "playback.changed", speaking: false });
  }
  return reduce(state, server("status", { phase: "idle", label: "Ready" }, "t-1"));
}

/** A page coming back to a reply that finished while it was away. */
function missedTurn(state = ready()) {
  const record = { turn: "t-1", phase: "idle", label: "Ready", heard: "weather?", context: {}, reply: LONG, answered: true, spoken: 2 };
  return reduce(state, server("hello.ack", { ready: true, turn: record }));
}

test("aReplyThisPageHeard_offersASmallReplay", () => {
  const vm = viewModel(spokenTurn());

  assert.deepEqual(vm.replyCard, { missed: false, label: "Replay", text: null });
  assert.equal(vm.label, "Ready");
});

test("aReplyMissedWhileAway_offersTheBigCardWithTheReplysOpening", () => {
  const vm = viewModel(missedTurn());

  assert.equal(vm.replyCard.missed, true);
  assert.equal(vm.replyCard.label, "Play reply");
  assert.ok(vm.replyCard.text.startsWith("It is noon in Lisbon"));
  assert.ok(vm.replyCard.text.length < LONG.length);
  assert.ok(vm.replyCard.text.endsWith("…"));
  assert.equal(vm.label, "Reply ready");
  assert.equal(vm.main.action, "talk");
});

test("aSpokenReplyThePageNeverPlayed_countsAsMissed", () => {
  assert.equal(viewModel(spokenTurn({ played: false })).replyCard.missed, true);
});

test("aReplyHeardBeforeAReload_isNotMissedAfterIt", () => {
  const restored = reduce(initialState(), { type: "saved.restored", heardTurn: "t-1" });

  const vm = viewModel(missedTurn(reduce(restored, { type: "connection.changed", status: "open" })));

  assert.equal(vm.replyCard.missed, false);
});

test("aFinishedTurnWithNothingSpoken_offersNoCard", () => {
  const record = { turn: "t-1", phase: "idle", label: "Ready", reply: "```code```", answered: true, spoken: 0 };

  const state = reduce(ready(), server("hello.ack", { ready: true, turn: record }));

  assert.equal(viewModel(state).replyCard, null);
});

test("theCard_hidesWhileSpeakingOrDuringTheNextTurn", () => {
  const speaking = reduce(spokenTurn(), { type: "playback.changed", speaking: true, turn: "t-1" });
  const nextTurn = reduce(spokenTurn(), { type: "turn.started", turn: "t-2", mode: "voice" });

  assert.equal(viewModel(speaking).replyCard, null);
  assert.equal(viewModel(nextTurn).replyCard, null);
});

test("theCard_hidesWhileOffline", () => {
  const offline = reduce(missedTurn(), { type: "connection.changed", status: "reconnecting" });

  assert.equal(viewModel(offline).replyCard, null);
});

test("endSession_forgetsTheReply", () => {
  const state = reduce(missedTurn(), { type: "session.ended" });

  assert.equal(viewModel(state).replyCard, null);
  assert.equal(state.heardTurn, null);
});

test("replayCaptions_areTakenForTheReplyBeingReplayed", () => {
  let state = missedTurn();

  state = reduce(state, server("reply.segment", { segment: 1, text: "Bring a jacket." }, "t-1"));

  assert.equal(state.captions.turn, "t-1");
  assert.equal(state.captions.texts[1], "Bring a jacket.");
});

test("replayUnavailable_showsWhyAndDropsTheCard", () => {
  const error = { code: "replay_unavailable", message: "No longer kept.", retryable: false };

  const state = reduce(missedTurn(), server("error", error, "t-1"));

  assert.deepEqual(state.error, error);
  assert.equal(viewModel(state).replyCard, null);
});

test("anAdoptedTurnsSpokenReply_isMissedOnceItEnds", () => {
  const record = { turn: "t-1", phase: "synthesizing", label: "Preparing speech…", heard: "weather?", reply: LONG, answered: true };
  let state = reduce(ready(), server("hello.ack", { ready: true, turn: record }));

  state = reduce(state, server("reply.segment", { segment: 0, text: "It is noon." }, "t-1"));
  state = reduce(state, server("status", { phase: "idle", label: "Ready" }, "t-1"));

  assert.equal(viewModel(state).replyCard.missed, true);
});

test("playLastReply_asksTheBridgeForItInsideTheTap", () => {
  const { controller, transport, player } = appRig();
  controller.dispatch(server("hello.ack", { ready: true, turn: { turn: "t-9", phase: "idle", label: "Ready", reply: "Hi.", answered: true, spoken: 1 } }));

  controller.playLastReply();

  assert.deepEqual(player.calls.slice(0, 2), [["unlock"], ["beginTurn", "t-9"]]);
  assert.deepEqual(transport.sent.at(-1), { type: "reply.replay", payload: {}, turn: "t-9" });
});

test("playLastReply_withNoReplyKept_doesNothing", () => {
  const { controller, transport } = appRig();

  controller.playLastReply();

  assert.equal(transport.sent.length, 0);
});

test("playLastReply_whenTheSendFails_saysSo", () => {
  const { controller, transport } = appRig();
  controller.dispatch(server("hello.ack", { ready: true, turn: { turn: "t-9", phase: "idle", label: "Ready", reply: "Hi.", answered: true, spoken: 1 } }));
  transport.open = false;

  controller.playLastReply();

  assert.equal(controller.state.error.code, "send_failed");
});

test("onSpeaking_recordsWhichTurnWasHeard", () => {
  const { controller, player } = appRig();
  player.turn = "t-4";

  controller.onSpeaking(true);

  assert.equal(controller.state.heardTurn, "t-4");
});
