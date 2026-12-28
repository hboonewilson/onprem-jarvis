// The transcript from the bridge's history, and the past-sessions list
// (docs/plans/completed/plan-persistent-turns.md, slice 3).

import assert from "node:assert/strict";
import { test } from "node:test";

import { dayLabel, pastViewModel } from "../../../web/past_view.js";
import { initialState, reduce } from "../../../web/core/state.js";
import { appRig } from "./core/controller_rig.mjs";

const CURRENT = "agent:main:voice";
const OLD = "agent:main:voice-20261016-120000";
const turn = (id, extra = {}) => ({ turn: id, at: "2026-10-18T09:00:00Z", heard: `q ${id}`, context: {}, reply: `a ${id}`, outcome: "answered", ...extra });
const session = (key, extra = {}) => ({ key, started_at: "2026-10-16T12:00:00Z", last_at: "2026-10-16T12:30:00Z", turns: 3, title: "plan the trip", ...extra });

const server = (type, payload, id = null) => ({ type: "server.message", message: { type, turn: id, seq: null, payload } });

test("theCurrentSessionsTurns_becomeTheTranscript", () => {
  const state = reduce(initialState(), { type: "history.current", key: CURRENT, turns: [turn("t-1"), turn("t-2")] });

  assert.equal(state.currentSession, CURRENT);
  assert.deepEqual(state.entries.map((e) => e.id), ["t-1:user", "t-1:agent", "t-2:user", "t-2:agent"]);
});

test("theHistory_keepsEntriesForTurnsItDoesNotHaveYet_afterIt", () => {
  const running = { turn: "t-3", phase: "agent_running", label: "Thinking…", heard: "q t-3", reply: "a", answered: false };
  let state = reduce(initialState(), server("hello.ack", { ready: true, turn: running }));

  state = reduce(state, { type: "history.current", key: CURRENT, turns: [turn("t-1")] });

  assert.deepEqual(state.entries.map((e) => e.id), ["t-1:user", "t-1:agent", "t-3:user", "t-3:agent"]);
});

test("theHistory_replacesWhatThePageHadForTheSameTurn", () => {
  const finished = { turn: "t-1", phase: "idle", label: "Ready", heard: "q t-1", reply: "a t", answered: false };
  let state = reduce(initialState(), server("hello.ack", { ready: true, turn: finished }));

  state = reduce(state, { type: "history.current", key: CURRENT, turns: [turn("t-1")] });

  assert.deepEqual(state.entries.map((e) => e.text), ["q t-1", "a t-1"]);
});

function listed() {
  let state = reduce(initialState(), { type: "past.opened" });
  return reduce(state, { type: "past.listed", current: CURRENT, sessions: [session(CURRENT, { last_at: "2026-10-18T09:00:00Z" }), session(OLD)] });
}

test("openingPastSessions_listsThemWithTheCurrentOneMarked", () => {
  const vm = pastViewModel(listed());

  assert.equal(vm.open, true);
  assert.equal(vm.viewing, false);
  assert.equal(vm.toggleLabel, "Back");
  assert.equal(vm.banner, null);
  assert.deepEqual(vm.list.map((s) => [s.key, s.title, s.current, s.turns]), [
    [CURRENT, "plan the trip", true, "3 turns"],
    [OLD, "plan the trip", false, "3 turns"],
  ]);
});

test("aSessionWithoutWords_isTitledUntitled", () => {
  const state = reduce(reduce(initialState(), { type: "past.opened" }), { type: "past.listed", current: CURRENT, sessions: [session(OLD, { title: "", turns: 1 })] });

  const [item] = pastViewModel(state).list;
  assert.equal(item.title, "Untitled");
  assert.equal(item.turns, "1 turn");
});

test("whileClosed_theTranscriptShowsTheCurrentSession", () => {
  const vm = pastViewModel(initialState());

  assert.deepEqual(
    { open: vm.open, list: vm.list, title: vm.title, toggleLabel: vm.toggleLabel },
    { open: false, list: null, title: "Transcript", toggleLabel: "Past sessions" },
  );
});

test("whileLoadingOrFailed_theListSaysSo", () => {
  const loading = pastViewModel(reduce(initialState(), { type: "past.opened" }));
  const failed = pastViewModel(reduce(reduce(initialState(), { type: "past.opened" }), { type: "past.failed" }));

  assert.match(loading.note, /Loading/);
  assert.match(failed.note, /Couldn’t load/);
});

test("viewingAPastSession_showsItsTurnsReadOnlyUnderItsTitle", () => {
  let state = reduce(listed(), { type: "past.viewing", key: OLD });
  state = reduce(state, { type: "past.viewed", key: OLD, turns: [turn("o-1")] });

  const vm = pastViewModel(state);
  assert.equal(vm.viewing, true);
  assert.equal(vm.title, "Past session");
  assert.equal(vm.banner.title, "plan the trip");
  assert.match(vm.banner.when, /\d/);
  assert.equal(vm.list, null);
  assert.deepEqual(vm.entries.map((e) => e.id), ["o-1:user", "o-1:agent"]);
});

test("aViewedSessionThatArrivesLate_isIgnoredIfAnotherWasPicked", () => {
  let state = reduce(listed(), { type: "past.viewing", key: OLD });
  state = reduce(state, { type: "past.closed" });

  state = reduce(state, { type: "past.viewed", key: OLD, turns: [turn("o-1")] });

  assert.equal(state.past.viewing, null);
});

test("startingATurn_goesBackToTheCurrentSession", () => {
  const viewing = reduce(listed(), { type: "past.viewing", key: OLD });

  const state = reduce(viewing, { type: "turn.started", turn: "t-9", mode: "voice" });

  assert.equal(state.past.open, false);
  assert.equal(state.past.viewing, null);
});

class FakeHistory {
  constructor() {
    this.asked = [];
    this.fail = false;
    this.sessionsAnswer = { current: CURRENT, sessions: [session(CURRENT), session(OLD)] };
  }

  async sessions() {
    this.asked.push("sessions");
    if (this.fail) throw new Error("down");
    return this.sessionsAnswer;
  }

  async turns(key) {
    this.asked.push(`turns ${key}`);
    if (this.fail) throw new Error("down");
    return { key, turns: [turn(key === CURRENT ? "t-1" : "o-1")] };
  }
}

function rig() {
  const history = new FakeHistory();
  return { history, ...appRig({ history }) };
}

test("whenTheBridgeIsReady_theTranscriptLoadsFromHistory", async () => {
  const { controller, history } = rig();

  await controller.historyLoading;

  assert.deepEqual(history.asked, ["sessions", `turns ${CURRENT}`]);
  assert.equal(controller.state.currentSession, CURRENT);
  assert.equal(controller.state.entries[0].id, "t-1:user");
});

test("aHistoryThatCannotLoad_leavesTheLiveTranscriptAndLogs", async () => {
  const history = new FakeHistory();
  history.fail = true;
  const { controller, log } = appRig({ history });

  await controller.historyLoading;

  assert.deepEqual(controller.state.entries, []);
  assert.equal(log.named("web.app.history.failed").length, 1);
});

test("togglePast_listsTheSessionsThenCloses", async () => {
  const { controller } = rig();
  await controller.historyLoading;

  await controller.togglePast();
  const opened = controller.state.past;
  await controller.togglePast();

  assert.equal(opened.status, "ready");
  assert.equal(opened.sessions.length, 2);
  assert.equal(controller.state.past.open, false);
});

test("viewSession_loadsAPastSessionsTurns", async () => {
  const { controller } = rig();
  await controller.togglePast();

  await controller.viewSession(OLD);

  assert.equal(controller.state.past.viewing.status, "ready");
  assert.equal(controller.state.past.viewing.entries[0].id, "o-1:user");
});

test("viewSession_ofTheCurrentSession_justGoesBack", async () => {
  const { controller, history } = rig();
  await controller.historyLoading;
  await controller.togglePast();
  history.asked.length = 0;

  await controller.viewSession(CURRENT);

  assert.equal(controller.state.past.open, false);
  assert.deepEqual(history.asked, []);
});

test("viewSession_thatFails_saysSo", async () => {
  const { controller, history } = rig();
  await controller.togglePast();
  history.fail = true;

  await controller.viewSession(OLD);

  assert.equal(controller.state.past.viewing.status, "failed");
  assert.match(pastViewModel(controller.state).note, /Couldn’t load/);
});


test("dayLabel_namesTodayAndYesterday_thenTheDate", () => {
  const now = new Date(2026, 9, 18, 9, 0);

  assert.equal(dayLabel(new Date(2026, 9, 18, 0, 5), now), "Today");
  assert.equal(dayLabel(new Date(2026, 9, 17, 23, 55), now), "Yesterday");
  assert.notEqual(dayLabel(new Date(2026, 9, 14, 12, 0), now), "Yesterday");
  assert.match(dayLabel(new Date(2026, 9, 14, 12, 0), now), /14/);
});

test("eachListedSession_carriesItsDayAndTime_forGrouping", () => {
  const [item] = pastViewModel(listed(), new Date("2026-10-18T12:00:00Z")).list;

  assert.equal(typeof item.day, "string");
  assert.match(item.time, /\d/);
});
