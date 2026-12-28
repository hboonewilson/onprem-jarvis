// The context tray: the agent's skills, picked into a tray that rides along
// with the next turn (docs/plans/completed/plan-context-tray.md, slice 1).

import assert from "node:assert/strict";
import { test } from "node:test";

import { MAX_TRAY_SKILLS } from "../../../../web/core/context.js";
import { initialState, reduce } from "../../../../web/core/state.js";

const server = (type, payload, turn = null) => ({ type: "server.message", message: { type, turn, seq: null, payload } });
const SKILLS = [
  { name: "github", description: "Issues and pull requests." },
  { name: "weather", description: "Forecasts." },
];

function withSkills(skills = SKILLS) {
  let state = reduce(initialState(), { type: "connection.changed", status: "open" });
  state = reduce(state, server("hello.ack", { ready: true }));
  return reduce(state, server("skills", { skills }));
}

const pick = (state, ...names) => names.reduce((s, name) => reduce(s, { type: "tray.toggled", name }), state);

test("skills_beforeAnyListing_areIdleAndEmpty", () => {
  assert.deepEqual(initialState().skills, { status: "idle", items: [] });
  assert.deepEqual(initialState().tray, []);
});

test("skills_requested_isLoadingAndKeepsWhatItHad", () => {
  const state = reduce(withSkills(), { type: "skills.requested" });

  assert.equal(state.skills.status, "loading");
  assert.deepEqual(state.skills.items, SKILLS);
});

test("skills_listed_areReady", () => {
  assert.deepEqual(withSkills().skills, { status: "ready", items: SKILLS });
});

test("skills_unavailable_marksTheListFailedWithoutAnErrorLine", () => {
  const state = reduce(withSkills(), server("error", { code: "skills_unavailable", message: "x", retryable: true }));

  assert.equal(state.skills.status, "failed");
  assert.equal(state.error, null, "the sidebar says so; the voice state is fine");
});

test("tray_toggled_addsThenRemoves", () => {
  const state = pick(withSkills(), "weather", "github", "weather");

  assert.deepEqual(state.tray, ["github"]);
});

test("tray_holdsAtMostWhatOpenClawResolvesInOneMessage", () => {
  const many = Array.from({ length: MAX_TRAY_SKILLS + 1 }, (_, i) => ({ name: `s${i}`, description: "" }));

  const state = pick(withSkills(many), ...many.map((s) => s.name));

  assert.equal(state.tray.length, MAX_TRAY_SKILLS);
});

test("tray_removedAndCleared", () => {
  const state = pick(withSkills(), "weather", "github");

  assert.deepEqual(reduce(state, { type: "tray.removed", name: "weather" }).tray, ["github"]);
  assert.deepEqual(reduce(state, { type: "tray.cleared" }).tray, []);
});

test("tray_relisting_dropsSkillsThatAreGone", () => {
  const state = pick(withSkills(), "weather", "github");

  const next = reduce(state, server("skills", { skills: [SKILLS[1]] }));

  assert.deepEqual(next.tray, ["weather"]);
});

test("turnStarted_takesTheTrayWithTheTurnAndEmptiesIt", () => {
  const state = reduce(pick(withSkills(), "weather"), { type: "turn.started", turn: "t", mode: "text", text: "rain?", skills: ["weather"] });

  assert.deepEqual(state.tray, []);
  assert.deepEqual(state.entries.at(-1).skills, ["weather"]);
});

test("voiceTurn_theTranscriptCarriesTheTurnsSkills", () => {
  let state = reduce(pick(withSkills(), "weather"), { type: "turn.started", turn: "t", mode: "voice", skills: ["weather"] });

  state = reduce(state, server("transcript", { text: "rain?" }, "t"));

  assert.deepEqual(state.entries.at(-1), { id: "t:user", turn: "t", role: "user", text: "rain?", pending: false, interrupted: false, skills: ["weather"] });
});

test("turnWithoutSkills_entryHasNoSkills", () => {
  const state = reduce(withSkills(), { type: "turn.started", turn: "t", mode: "text", text: "hi" });

  assert.equal(state.entries.at(-1).skills, undefined);
});

test("tray_restored_putsBackATurnThatCouldNotStart", () => {
  const state = reduce(withSkills(), { type: "tray.restored", skills: ["weather"] });

  assert.deepEqual(state.tray, ["weather"]);
});

test("sidebar_hiddenSheetAndQuery", () => {
  let state = reduce(initialState(), { type: "sidebar.toggled" });
  state = reduce(state, { type: "sidebar.sheet.toggled" });
  state = reduce(state, { type: "sidebar.query", query: "wea" });

  assert.deepEqual([state.sidebarHidden, state.sidebarOpen, state.query], [true, true, "wea"]);
});

test("sessionEnded_emptiesTheTray", () => {
  const state = reduce(pick(withSkills(), "weather"), { type: "session.ended" });

  assert.deepEqual(state.tray, []);
});
