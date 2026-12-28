// The phone check: what only the iPhone can test, proved from the bridge log.
import assert from "node:assert/strict";
import { test } from "node:test";

import { PHONE_CHECKS, parseLog, phoneReport, renderReport } from "../scripts/phone.ts";

const line = (event: string, fields: object = {}, level = "INFO", ts = "2026-10-22T16:30:00.000Z") =>
  JSON.stringify({ ts, level, event, logger: "x", ...fields });

/** A log in which every check passed. */
const ALL = [
  line("bridge.session.hello", { ready: true }),
  line("bridge.client.mic.recording.stopped", { bytes: 91695 }),
  line("bridge.client.player.reply.finished", { segments: 3 }),
  line("bridge.reply.replayed", { segments: 6 }),
  line("bridge.client.app.turn.started", { mode: "text", files: 1 }),
  line("bridge.voice_session.rotated", { key: "agent:main:voice-2" }),
  line("bridge.client.app.turn.started", { mode: "voice", skills: 1, files: 0 }),
  line("bridge.client.app.turn.started", { mode: "text", attachments: 1 }),
];

test("log lines that are not JSON events are skipped", () => {
  assert.deepEqual(parseLog(["INFO: Uvicorn running", "", line("bridge.session.hello", { ready: true })]).length, 1);
});

test("every check passes on a log with all the proof", () => {
  const report = phoneReport(parseLog(ALL), PHONE_CHECKS);

  assert.ok(report.results.every((r) => r.passed));
});

const missing = [
  { description: "no connection", drop: "bridge.session.hello", fails: 0 },
  { description: "nothing recorded", drop: "bridge.client.mic.recording.stopped", fails: 1 },
  { description: "no reply heard", drop: "bridge.client.player.reply.finished", fails: 2 },
  { description: "no missed reply replayed", drop: "bridge.reply.replayed", fails: 3 },
  { description: "no new session", drop: "bridge.voice_session.rotated", fails: 5 },
  // Three checks read a turn's own fields: the quote, the skill and the file.
  { description: "no turn with a skill, a note or a file", drop: "bridge.client.app.turn.started", fails: [4, 6, 7] },
];

for (const c of missing) {
  test(`a check fails without its proof: ${c.description}`, () => {
    const report = phoneReport(parseLog(ALL.filter((l) => !l.includes(`"${c.drop}"`))), PHONE_CHECKS);

    assert.deepEqual(report.results.flatMap((r, i) => (r.passed ? [] : [i])), [c.fails].flat());
  });
}

test("a spoken turn with a note does not prove the selection check", () => {
  const log = [...ALL.slice(0, 4), line("bridge.client.app.turn.started", { mode: "voice", files: 1 })];

  assert.equal(phoneReport(parseLog(log), PHONE_CHECKS).results[4].passed, false);
});

test("a turn without files does not prove the note check", () => {
  const log = [...ALL.slice(0, 4), line("bridge.client.app.turn.started", { mode: "text", files: 0 })];

  assert.equal(phoneReport(parseLog(log), PHONE_CHECKS).results[4].passed, false);
});

test("a note the bridge dropped fails the note check", () => {
  const log = [...ALL, line("bridge.turn.context.dropped", { files: ["/x"] })];

  assert.equal(phoneReport(parseLog(log), PHONE_CHECKS).results[4].passed, false);
});

// Seen on 2026-10-22: after a reply played, the next recordings caught almost nothing.
test("a stalled recording fails the talk-again check", () => {
  const log = [...ALL, line("bridge.client.app.recording.stalled", { turn: "t-2" }, "WARNING")];

  assert.equal(phoneReport(parseLog(log), PHONE_CHECKS).results[2].passed, false);
});

test("client warnings and errors are listed as problems", () => {
  const log = [...ALL, line("bridge.client.player.unlock.failed", { error: "AbortError" }, "WARNING")];

  const { problems } = phoneReport(parseLog(log), PHONE_CHECKS);

  assert.deepEqual(problems.map((p) => p.event), ["bridge.client.player.unlock.failed"]);
});

test("an unproved check names the condition the log did not meet", () => {
  const log = [...ALL.slice(0, 4), line("bridge.client.app.turn.started", { mode: "text", files: 0 })];

  assert.match(renderReport(phoneReport(parseLog(log), PHONE_CHECKS)), /no bridge\.client\.app\.turn\.started with mode text and files > 0/);
});

test("the report names each step and how many passed", () => {
  const text = renderReport(phoneReport(parseLog(ALL.slice(1)), PHONE_CHECKS));

  assert.match(text, /7\/8 passed/);
  assert.match(text, /✗ 1\. /);
});
