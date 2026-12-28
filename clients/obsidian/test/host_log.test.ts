// Host events waiting for a connection to carry them.
//
// `web.host.plugin.loaded` and `web.host.panel.opened` happen before any
// socket is open, and `Transport.send` drops a frame on a closed socket
// (web/core/transport.js), so the lines worth having most would be the ones
// never sent. `HostLog` holds them until a panel reports an open connection.
import assert from "node:assert/strict";
import { test } from "node:test";

import { HostLog, MAX_WAITING } from "../src/host_log.ts";

type Line = [string, string, Record<string, string | number | boolean>];

function sink(): { lines: Line[]; log: (level: string, event: string, fields?: object) => void } {
  const lines: Line[] = [];
  return {
    lines,
    log: (level, event, fields = {}) => lines.push([level, event, fields as Line[2]]),
  };
}

test("an event with nowhere to go yet is not lost", () => {
  const host = new HostLog();
  const { lines, log } = sink();
  host.event("web.host.plugin.loaded", { ms: 12 });

  host.open(log);

  assert.deepEqual(lines, [["info", "web.host.plugin.loaded", { ms: 12 }]]);
});

test("what waited is sent in the order it happened", () => {
  const host = new HostLog();
  const { lines, log } = sink();
  host.event("web.host.plugin.loaded", { ms: 12 });
  host.event("web.host.panel.opened", { mode: "tab" });

  host.open(log);

  assert.deepEqual(
    lines.map(([, event]) => event),
    ["web.host.plugin.loaded", "web.host.panel.opened"],
  );
});

test("an event after the connection opened goes straight out", () => {
  const host = new HostLog();
  const { lines, log } = sink();
  host.open(log);

  host.event("web.host.ribbon.tapped");

  assert.deepEqual(lines, [["info", "web.host.ribbon.tapped", {}]]);
});

test("a warning keeps its level", () => {
  const host = new HostLog();
  const { lines, log } = sink();
  host.open(log);

  host.warn("web.host.storage.failed", { action: "write" });

  assert.deepEqual(lines, [["warn", "web.host.storage.failed", { action: "write" }]]);
});

test("a closed connection holds the next events for the one after it", () => {
  const host = new HostLog();
  const first = sink();
  host.open(first.log);
  host.close();

  host.event("web.host.panel.closed", { ms: 30 });
  const second = sink();
  host.open(second.log);

  assert.deepEqual(first.lines, [], "the panel that went away sends nothing more");
  assert.deepEqual(second.lines, [["info", "web.host.panel.closed", { ms: 30 }]]);
});

test("past the cap the earliest lines are the ones kept", () => {
  const host = new HostLog();
  const { lines, log } = sink();
  for (let i = 0; i < MAX_WAITING + 3; i += 1) host.event("web.host.ribbon.tapped", { seq: i });

  host.open(log);

  assert.equal(lines.length, MAX_WAITING + 1, "the kept lines, and one saying what was lost");
  assert.deepEqual(lines[0], ["info", "web.host.ribbon.tapped", { seq: 0 }]);
});

test("the lines lost waiting for a connection are counted", () => {
  const host = new HostLog();
  const { lines, log } = sink();
  for (let i = 0; i < MAX_WAITING + 3; i += 1) host.event("web.host.ribbon.tapped", { seq: i });

  host.open(log);

  assert.deepEqual(lines.at(-1), ["warn", "web.host.log.dropped", { chunks: 3 }]);
});

test("nothing lost means no line about losses", () => {
  const host = new HostLog();
  const { lines, log } = sink();
  host.event("web.host.plugin.loaded", { ms: 1 });

  host.open(log);

  assert.equal(
    lines.some(([, event]) => event === "web.host.log.dropped"),
    false,
  );
});
