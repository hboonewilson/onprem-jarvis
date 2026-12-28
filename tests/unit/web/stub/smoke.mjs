// Headless round trip against the stub bridge over loopback, with the real
// Transport, Controller and Player. Only the audio element and microphone are
// faked, since those need hardware and are verified manually in a browser.
// Not part of the unit suite (it opens a socket):
//
//   node tests/unit/web/stub/smoke.mjs

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

import { Controller } from "../../../../web/core/controller.js";
import { Player } from "../../../../web/core/player.js";
import { Transport } from "../../../../web/core/transport.js";
import { DEFAULT_TTS, startStub } from "./server.mjs";

const TIMEOUT_MS = 5000;
const quiet = () => {};

class CannedMic {
  recording = false;
  async acquire() {}
  record(onChunk) {
    this.recording = true;
    this.onChunk = onChunk;
    onChunk({ seq: 0, final: false, mime: "audio/webm;codecs=opus", bytes: new Uint8Array(1234) });
  }
  async stop() {
    this.recording = false;
    this.onChunk({ seq: 1, final: true, mime: "audio/webm;codecs=opus", bytes: new Uint8Array() });
  }
  async cancel() {
    this.recording = false;
  }
}

function harness(port) {
  const played = [];
  const connections = [];
  const waiters = new Set();
  let controller;
  const transport = new Transport({
    url: `ws://127.0.0.1:${port}/ws`,
    createSocket: (url) => new WebSocket(url),
    setTimer: setTimeout,
    clearTimer: clearTimeout,
    log: quiet,
    onMessage: (m) => controller.onServerMessage(m),
    onAudio: (h, p) => controller.onAudio(h, p),
    onConnection: (status) => {
      connections.push(status);
      controller.onConnection(status);
    },
  });
  const player = new Player({
    createAudio: () => ({ play: async () => {}, pause: quiet }),
    createObjectURL: (blob) => (played.push(blob), "blob:smoke"),
    revokeObjectURL: quiet,
    log: quiet,
    onError: (e) => controller.onPlaybackError(e),
  });
  let n = 0;
  controller = new Controller({
    transport,
    mic: new CannedMic(),
    player,
    newTurnId: () => `smoke-${++n}`,
    page: { hides: 0 },
    log: quiet,
    onState: () => {
      for (const w of waiters) w();
    },
  });
  const until = (label, predicate) =>
    new Promise((resolveWait, reject) => {
      const timer = setTimeout(() => reject(new Error(`Timed out waiting for: ${label}`)), TIMEOUT_MS);
      const check = () => {
        if (!predicate(controller.state)) return;
        clearTimeout(timer);
        waiters.delete(check);
        resolveWait();
      };
      waiters.add(check);
      check();
    });
  return { controller, transport, played, connections, until };
}

async function main() {
  const tone = new Uint8Array(await readFile(DEFAULT_TTS));
  const server = await startStub({ port: 0, ttsBytes: tone, stepMs: 5 });
  const { controller, transport, played, connections, until } = harness(server.address().port);
  const check = (name) => console.log(`ok - ${name}`);

  transport.connect();
  await until("ready", (s) => s.ready);
  check("hello / hello.ack handshake");

  controller.sendText("hello stub");
  await until("text turn ends", (s) => s.turn === null);
  assert.equal(controller.state.entries.at(-1).text, "You said: hello stub. This is the stub bridge.");
  assert.deepEqual(new Uint8Array(await played[0].arrayBuffer()), tone);
  check("text round trip; scrambled+duplicated tts.chunk reassembled byte-identical to the Ogg");

  controller.setVolume(0);
  assert.equal(controller.state.volume, 0);
  await controller.tapMic();
  await controller.tapMic();
  await until("voice turn ends", (s) => s.turn === null);
  assert.equal(controller.state.entries.at(-2).text, "(stub) heard 1234 bytes of audio/webm;codecs=opus");
  assert.equal(played.length, 2);
  assert.deepEqual(connections, ["connecting", "open"]);
  check("voice round trip while muted; MIME reported; socket never reconnected");

  await until("skills listed", (s) => s.skills.status === "ready");
  controller.toggleSkill("weather");
  controller.sendText("with a skill");
  await until("skill turn ends", (s) => s.turn === null && s.entries.at(-1).text.includes("with a skill"));
  assert.deepEqual(controller.state.entries.at(-2).skills, ["weather"]);
  assert.deepEqual(controller.state.tray, []);
  check("skills listed; a picked skill rides along with the turn and leaves the tray");

  controller.showTab("files");
  await until("files listed", (s) => s.files.status === "ready");
  controller.toggleFile("/stub/vault/notes/ideas.md");
  controller.sendText("with a file");
  await until("file turn ends", (s) => s.turn === null && s.entries.at(-1).text.includes("with a file"));
  assert.deepEqual(controller.state.entries.at(-2).files, ["/stub/vault/notes/ideas.md"]);
  check("files tab synced; a picked file rides along with the turn");

  controller.sendText("/drop");
  await until("connection_lost", (s) => s.error?.code === "connection_lost");
  await until("ready again", (s) => s.ready);
  controller.sendText("after the drop");
  await until("post-drop turn ends", (s) => s.turn === null && s.entries.at(-1).text.includes("after the drop"));
  check("mid-turn disconnect recovered without reload");

  transport.close();
  server.close();
}

main().catch((error) => {
  console.error(`not ok - ${error.message}`);
  process.exit(1);
});
