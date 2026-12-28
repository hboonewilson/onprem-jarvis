// The history API client and how its turns become transcript entries
// (docs/plans/completed/plan-persistent-turns.md, slice 3).

import assert from "node:assert/strict";
import { test } from "node:test";

import { HistoryClient, HistoryUnavailable, entriesFromTurns } from "../../../../web/core/history.js";
import { recordingLog } from "../helpers.mjs";

const SESSIONS = {
  current: "agent:main:voice",
  sessions: [{ key: "agent:main:voice", started_at: "2026-10-18T09:00:00Z", last_at: "2026-10-18T09:05:00Z", turns: 2, title: "weather?" }],
};
const TURN = {
  turn: "t-1",
  at: "2026-10-18T09:00:00Z",
  heard: "weather?",
  context: { skills: ["weather"], files: [] },
  reply: "Sunny.",
  outcome: "answered",
};

function client(answers) {
  const asked = [];
  const fetch = async (path, init) => {
    asked.push({ path, init });
    const answer = answers.shift();
    if (answer instanceof Error) throw answer;
    return { ok: answer.status === 200, status: answer.status, json: async () => answer.body };
  };
  return { history: new HistoryClient({ fetch, log: recordingLog() }), asked };
}

test("sessions_fetchesTheListUncached", async () => {
  const { history, asked } = client([{ status: 200, body: SESSIONS }]);

  assert.deepEqual(await history.sessions(), SESSIONS);
  assert.equal(asked[0].path, "/api/sessions");
  assert.equal(asked[0].init.cache, "no-store");
});

test("turns_escapesTheSessionKeyInThePath", async () => {
  const { history, asked } = client([{ status: 200, body: { key: "agent:main:voice", turns: [TURN] } }]);

  const answer = await history.turns("agent:main:voice");

  assert.equal(asked[0].path, "/api/sessions/agent%3Amain%3Avoice/turns");
  assert.deepEqual(answer.turns, [TURN]);
});

test("aFailedRequest_isHistoryUnavailableNamingTheStatus", async () => {
  const { history } = client([{ status: 404, body: { error: "no history here" } }]);

  await assert.rejects(history.sessions(), (error) => error instanceof HistoryUnavailable && /404/.test(error.message));
});

test("anAnswerOfTheWrongShape_isHistoryUnavailable", async () => {
  const { history } = client([{ status: 200, body: { current: 3, sessions: "no" } }]);

  await assert.rejects(history.sessions(), HistoryUnavailable);
});

test("aTurnOfTheWrongShape_isHistoryUnavailable", async () => {
  const { history } = client([{ status: 200, body: { key: "k", turns: [{ ...TURN, heard: 5 }] } }]);

  await assert.rejects(history.turns("k"), HistoryUnavailable);
});

test("entriesFromTurns_givesEachTurnItsWordsAndReply", () => {
  const [user, agent] = entriesFromTurns([TURN]);

  assert.deepEqual(user, { id: "t-1:user", turn: "t-1", role: "user", text: "weather?", skills: ["weather"], pending: false, interrupted: false });
  assert.deepEqual(agent, { id: "t-1:agent", turn: "t-1", role: "agent", text: "Sunny.", pending: false, interrupted: false });
});

test("entriesFromTurns_aTurnCutShort_showsItsReplyAsInterrupted", () => {
  const [, agent] = entriesFromTurns([{ ...TURN, outcome: "interrupted", reply: "Sun" }]);

  assert.equal(agent.interrupted, true);
});

test("entriesFromTurns_aTurnWithNoReply_hasOnlyTheUsersWords", () => {
  assert.equal(entriesFromTurns([{ ...TURN, reply: null, outcome: "agent_failed" }]).length, 1);
});

test("entriesFromTurns_aPastTurnsUploads_areNamedNotIdentified", () => {
  // The files themselves are deleted when a session ends; the bridge keeps
  // their names with the turn so a reopened session shows the same chips.
  const [user] = entriesFromTurns([
    {
      ...TURN,
      context: { ...TURN.context, attachments: ["abc123XYZ"] },
      attachments: [{ id: "abc123XYZ", name: "Post_chiefs_run.gpx", bytes: 9 }],
    },
  ]);

  assert.deepEqual(user.attachments, ["Post_chiefs_run.gpx"]);
});
