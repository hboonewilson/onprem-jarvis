// The client core's exit test: the minimal shell (web/core/example/minimal.js),
// which uses only the core's public API, completes a text turn against the
// stub bridge over loopback. The platform is Node's own WebSocket, fetch and
// timers; only the audio element is faked, since Node has none. Not part of
// the unit suite (it opens a socket):
//
//   node tests/unit/web/stub/minimal_shell.mjs

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

import { startMinimal } from "../../../../web/core/example/minimal.js";
import { DEFAULT_TTS, startStub } from "./server.mjs";

const TIMEOUT_MS = 5000;
const quiet = () => {};

/** Node as the host: real network and timers, a silent stand-in for audio. */
const nodePlatform = {
  createSocket: (url) => new WebSocket(url),
  setTimer: setTimeout,
  clearTimer: clearTimeout,
  now: () => performance.now(),
  fetch: (url, init) => fetch(url, init),
  createRecorder: () => {
    throw new Error("no microphone in Node");
  },
  createAudio: () => ({ volume: 1, play: async () => {}, pause: quiet }),
  createObjectURL: () => "blob:node",
  revokeObjectURL: quiet,
  randomUUID: () => crypto.randomUUID(),
  console: { debug: quiet, info: quiet, warn: quiet, error: quiet },
};

async function main() {
  const tone = new Uint8Array(await readFile(DEFAULT_TTS));
  const server = await startStub({ port: 0, ttsBytes: tone, stepMs: 5 });
  const views = [];
  const waiters = new Set();
  const until = (label, predicate) =>
    new Promise((resolveWait, reject) => {
      const timer = setTimeout(() => reject(new Error(`Timed out waiting for: ${label}`)), TIMEOUT_MS);
      const check = () => {
        if (!views.length || !predicate(views.at(-1))) return;
        clearTimeout(timer);
        waiters.delete(check);
        resolveWait();
      };
      waiters.add(check);
      check();
    });

  const shell = startMinimal({
    bridgeUrl: `http://127.0.0.1:${server.address().port}`,
    platform: nodePlatform,
    show: (view) => {
      views.push(view);
      for (const w of waiters) w();
    },
  });

  await until("Send enabled", (v) => v.canSend);
  console.log("ok - minimal shell connected through the public API");

  shell.send("hello minimal");
  assert.equal(views.at(-1).phase, "thinking");
  const expected = "You said: hello minimal. This is the stub bridge.";
  await until("the reply", (v) => v.reply === expected && v.canSend);
  await until("the turn closes", (v) => !v.open);
  console.log("ok - minimal shell completed a text turn");

  shell.close();
  server.close();
}

main().catch((error) => {
  console.error(`not ok - ${error.message}`);
  process.exit(1);
});
