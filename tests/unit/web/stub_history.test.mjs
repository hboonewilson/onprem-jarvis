import assert from "node:assert/strict";
import { test } from "node:test";

import { HistoryClient } from "../../../web/core/history.js";
import { StubHistory } from "./stub/history.mjs";

// The page's own client checks the shapes, so the stub cannot drift from what it reads.
function client(history) {
  const fetch = async (path) => {
    const { status, body } = history.answer(path);
    return { ok: status === 200, status, json: async () => body };
  };
  return new HistoryClient({ fetch, log: () => {} });
}

const clock = () => {
  let n = 0;
  return () => new Date(Date.UTC(2026, 9, 22, 12, 0, n++)).toISOString();
};

// As the bridge: a session is saved with its first turn (`onprem_jarvis.bridge.history`).
test("history_namesTheCurrentSession_butListsItOnlyOnceItHasATurn", async () => {
  const history = new StubHistory({ now: clock() });
  const before = await client(history).sessions();
  history.record({ turn: "t-1", heard: "hi", reply: "hello" });
  const after = await client(history).sessions();

  assert.deepEqual([before.sessions, after.sessions.map((s) => s.key)], [[], [before.current]]);
});

test("history_keepsATurnInTheCurrentSession_inThePagesShape", async () => {
  const history = new StubHistory({ now: clock() });
  history.record({ turn: "t-1", heard: "hi", reply: "hello", files: ["/stub/vault/a.md"] });
  const reader = client(history);

  const { current } = await reader.sessions();
  const { turns } = await reader.turns(current);

  assert.deepEqual(
    turns.map(({ turn, heard, reply, outcome, context }) => ({ turn, heard, reply, outcome, context })),
    [{ turn: "t-1", heard: "hi", reply: "hello", outcome: "answered", context: { files: ["/stub/vault/a.md"] } }],
  );
});

test("history_newSession_becomesCurrent_andTheOldOneIsListedAfterIt", async () => {
  const history = new StubHistory({ now: clock() });
  history.record({ turn: "t-1", heard: "first question", reply: "a" });
  history.newSession();
  history.record({ turn: "t-2", heard: "second", reply: "b" });

  const { current, sessions } = await client(history).sessions();

  assert.equal(sessions[0].key, current);
  assert.deepEqual(sessions.map((s) => s.title), ["second", "first question"]);
});

test("history_unknownSession_isNotFound", () => {
  assert.equal(new StubHistory({ now: clock() }).answer("/api/sessions/nope/turns").status, 404);
});

test("history_otherPaths_areNotItsToAnswer", () => {
  assert.equal(new StubHistory({ now: clock() }).answer("/index.html"), null);
});
