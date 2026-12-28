import assert from "node:assert/strict";
import { test } from "node:test";

import { CONNECTION_LOST_ERROR, initialState, reduce } from "../../../../web/core/state.js";

// A page coming back catches up from the latest turn's record in hello.ack
// (docs/plans/completed/plan-persistent-turns.md).

const server = (type, payload, turn = null) => ({ type: "server.message", message: { type, turn, seq: null, payload } });
const open = (state = initialState()) => reduce(state, { type: "connection.changed", status: "open" });
const hello = (record, state = open()) => reduce(state, server("hello.ack", { ready: true, turn: record }));

const record = (overrides = {}) => ({
  turn: "t-1",
  phase: "agent_running",
  label: "Thinking…",
  heard: "what time is it",
  context: { skills: [], files: [] },
  answered: false,
  ...overrides,
});

const entry = (state, role) => state.entries.find((e) => e.role === role);

test("helloAck_withoutATurn_changesNothingButReadiness", () => {
  const state = reduce(open(), server("hello.ack", { ready: true }));

  assert.equal(state.ready, true);
  assert.equal(state.turn, null);
  assert.deepEqual(state.entries, []);
});

test("helloAck_withARunningTurn_adoptsIt", () => {
  const state = hello(record({ reply: "It is" }));

  assert.equal(state.turn, "t-1");
  assert.equal(state.phase, "agent_running");
  assert.equal(state.label, "Thinking…");
  assert.equal(state.answered, false);
  assert.equal(state.recording, false);
  assert.equal(entry(state, "user").text, "what time is it");
  assert.equal(entry(state, "agent").text, "It is");
  assert.equal(entry(state, "agent").pending, true);
});

test("adoptedTurn_takesTheFramesThatFollow", () => {
  let state = hello(record({ reply: "It is" }));

  state = reduce(state, server("reply.delta", { text: " noon" }, "t-1"));
  state = reduce(state, server("reply.final", { text: "It is noon." }, "t-1"));
  state = reduce(state, server("status", { phase: "idle", label: "Ready" }, "t-1"));

  assert.equal(entry(state, "agent").text, "It is noon.");
  assert.equal(entry(state, "agent").pending, false);
  assert.equal(state.turn, null);
});

test("helloAck_withAFinishedTurn_showsTheReplyAndStaysIdle", () => {
  const state = hello(record({ phase: "idle", label: "Ready", reply: "It is noon.", answered: true }));

  assert.equal(state.turn, null);
  assert.equal(state.phase, "idle");
  assert.equal(entry(state, "agent").text, "It is noon.");
  assert.equal(entry(state, "agent").pending, false);
  assert.equal(entry(state, "agent").interrupted, false);
});

test("helloAck_withATurnCutOffBeforeItsAnswer_showsTheReplyAsInterrupted", () => {
  const state = hello(record({ phase: "idle", label: "Ready", reply: "It is" }));

  assert.equal(entry(state, "agent").pending, false);
  assert.equal(entry(state, "agent").interrupted, true);
});

test("helloAck_withNothingHeardYet_addsNoEntries", () => {
  const state = hello(record({ phase: "idle", label: "Ready", heard: undefined }));

  assert.deepEqual(state.entries, []);
});

test("helloAck_keepsTheTurnsContextChips", () => {
  const state = hello(record({ context: { skills: ["weather"], files: ["/r/a.md"] } }));

  assert.deepEqual(entry(state, "user").skills, ["weather"]);
  assert.deepEqual(entry(state, "user").files, ["/r/a.md"]);
});

test("helloAck_replacesTheEntriesThePageAlreadyHadForThatTurn", () => {
  let state = reduce(open(), server("hello.ack", { ready: true }));
  state = reduce(state, { type: "turn.started", turn: "t-1", mode: "text", text: "what time is it" });
  state = reduce(state, server("reply.delta", { text: "It" }, "t-1"));
  state = reduce(state, { type: "connection.changed", status: "closed" });

  state = hello(record({ phase: "idle", label: "Ready", reply: "It is noon.", answered: true }), open(state));

  assert.equal(state.entries.length, 2);
  assert.equal(entry(state, "agent").text, "It is noon.");
  assert.equal(entry(state, "agent").interrupted, false);
});

function lostMidTurn() {
  let state = reduce(open(), server("hello.ack", { ready: true }));
  state = reduce(state, { type: "turn.started", turn: "t-1", mode: "text", text: "what time is it" });
  state = reduce(state, { type: "connection.changed", status: "closed" });
  return open(state);
}

test("connectionLost_saysTheAgentKeepsWorking", () => {
  const state = reduce(
    reduce(reduce(open(), server("hello.ack", { ready: true })), { type: "turn.started", turn: "t-1", mode: "text", text: "x" }),
    { type: "connection.changed", status: "closed" },
  );

  assert.equal(state.error, CONNECTION_LOST_ERROR);
  assert.match(CONNECTION_LOST_ERROR.message, /keeps working/);
});

test("reconnecting_toTheTurnItLost_clearsTheConnectionLostError", () => {
  const state = hello(record(), lostMidTurn());

  assert.equal(state.error, null);
  assert.equal(state.turn, "t-1");
});

test("reconnecting_toATurnThatFailed_showsWhyInsteadOfConnectionLost", () => {
  const failed = { code: "agent_failed", message: "The agent failed. Try again.", retryable: true };

  const state = hello(record({ phase: "idle", label: "Ready", error: failed }), lostMidTurn());

  assert.deepEqual(state.error, failed);
});

test("aFreshPage_isNotShownAnOldTurnsError", () => {
  const failed = { code: "agent_failed", message: "The agent failed. Try again.", retryable: true };

  const state = hello(record({ phase: "idle", label: "Ready", error: failed }));

  assert.equal(state.error, null);
});
