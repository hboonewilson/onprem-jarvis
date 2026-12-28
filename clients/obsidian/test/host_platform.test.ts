// The plug-in's own machinery: a bridge request that failed, and a vault
// whose local storage threw. Neither reaches `web/core`'s log on its own —
// the core sees a `FetchResult` that is not ok, or a `null` setting, and
// cannot say the host was at fault.
import assert from "node:assert/strict";
import { test } from "node:test";
import type { Platform } from "jarvis-core";

import { HostLog } from "../src/host_log.ts";
import { withHostLogging } from "../src/host_platform.ts";

type Line = [string, string, Record<string, string | number | boolean>];

function logging(): { lines: Line[]; host: HostLog } {
  const lines: Line[] = [];
  const host = new HostLog();
  host.open((level, event, fields = {}) => lines.push([level, event, fields as Line[2]]));
  return { lines, host };
}

/** A platform with only the members the wrapper touches. */
function fakePlatform(parts: Partial<Platform>): Platform {
  let ticks = 0;
  return { now: () => (ticks += 40), ...parts } as Platform;
}

test("a bridge request that answered with an error status is logged", async () => {
  const { lines, host } = logging();
  const platform = withHostLogging(
    fakePlatform({ fetch: async () => ({ ok: false, status: 503, json: async () => null }) }),
    host,
  );

  await platform.fetch("https://bridge.example.ts.net/api/sessions");

  assert.deepEqual(lines, [["warn", "web.host.request.failed", { outcome: "status", code: 503, ms: 40 }]]);
});

test("a request that threw says so, and keeps throwing", async () => {
  const { lines, host } = logging();
  const platform = withHostLogging(
    fakePlatform({
      fetch: () => Promise.reject(new TypeError("net::ERR_NAME_NOT_RESOLVED")),
    }),
    host,
  );

  await assert.rejects(() => platform.fetch("https://bridge.example.ts.net/api/sessions"), TypeError);

  assert.deepEqual(lines, [["warn", "web.host.request.failed", { outcome: "threw", code: 0, ms: 40, error: "TypeError" }]]);
});

test("a request that worked is not logged", async () => {
  const { lines, host } = logging();
  const platform = withHostLogging(
    fakePlatform({ fetch: async () => ({ ok: true, status: 200, json: async () => ({}) }) }),
    host,
  );

  await platform.fetch("https://bridge.example.ts.net/api/sessions");

  assert.deepEqual(lines, []);
});

test("the request's URL never reaches the log", async () => {
  const { lines, host } = logging();
  const platform = withHostLogging(
    fakePlatform({ fetch: async () => ({ ok: false, status: 404, json: async () => null }) }),
    host,
  );

  await platform.fetch("https://bridge.example.ts.net/api/sessions/secret-key");

  assert.equal(JSON.stringify(lines).includes("secret-key"), false);
});

test("a storage read that threw answers null and is logged", () => {
  const { lines, host } = logging();
  const platform = withHostLogging(
    fakePlatform({
      storage: {
        getItem: () => {
          throw new DOMException("blocked", "SecurityError");
        },
        setItem: () => undefined,
      },
    }),
    host,
  );

  assert.equal(platform.storage?.getItem("jarvis.volume") ?? null, null);
  assert.deepEqual(lines, [["warn", "web.host.storage.failed", { action: "read", error: "SecurityError" }]]);
});

test("a storage write that threw is given up, and logged", () => {
  const { lines, host } = logging();
  const platform = withHostLogging(
    fakePlatform({
      storage: {
        getItem: () => null,
        setItem: () => {
          throw new Error("full");
        },
      },
    }),
    host,
  );

  platform.storage?.setItem("jarvis.volume", "40");

  assert.deepEqual(lines, [["warn", "web.host.storage.failed", { action: "write", error: "Error" }]]);
});

test("storage that works passes the value through and logs nothing", () => {
  const { lines, host } = logging();
  const held = new Map<string, string>();
  const platform = withHostLogging(
    fakePlatform({
      storage: { getItem: (key) => held.get(key) ?? null, setItem: (key, value) => void held.set(key, value) },
    }),
    host,
  );

  platform.storage?.setItem("jarvis.volume", "40");

  assert.equal(platform.storage?.getItem("jarvis.volume"), "40");
  assert.deepEqual(lines, []);
});

test("the stored key and value never reach the log", () => {
  const { lines, host } = logging();
  const platform = withHostLogging(
    fakePlatform({
      storage: {
        getItem: () => null,
        setItem: () => {
          throw new Error("full");
        },
      },
    }),
    host,
  );

  platform.storage?.setItem("jarvis.bridge", "https://bridge.example.ts.net");

  assert.equal(JSON.stringify(lines).includes("bridge.example"), false);
});
