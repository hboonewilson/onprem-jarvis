import assert from "node:assert/strict";
import { test } from "node:test";

import { SAVED_KEY } from "../../../../web/core/saved.js";
import { encodeAudioFrame, PROTOCOL_VERSION } from "../../../../web/core/wire.js";
import * as core from "../../../../web/core/index.js";
import { FakeAudio, FakeSocket, manualTimers } from "../helpers.mjs";

const { bridgeEndpoints, createClient } = core;
const BRIDGE = "https://bridge.example.ts.net";

/** A host's APIs, all fake and all recorded. */
function fakePlatform({ volumeSettable = true, saved } = {}) {
  const sockets = [];
  const fetched = [];
  const lines = [];
  const items = new Map(saved === undefined ? [] : [[SAVED_KEY, JSON.stringify(saved)]]);
  let ids = 0;
  const platform = {
    ...manualTimers(),
    createSocket: (url) => {
      const socket = new FakeSocket(url);
      sockets.push(socket);
      return socket;
    },
    now: () => 0,
    fetch: async (url, init) => {
      fetched.push({ url, init });
      const body = url.endsWith("/api/sessions")
        ? { current: "s-1", sessions: [] }
        : { key: "s-1", turns: [] };
      return { ok: true, status: 200, json: async () => body };
    },
    getUserMedia: undefined,
    createRecorder: () => {
      throw new Error("no recorder in this test");
    },
    createAudio: (url) => {
      const audio = new FakeAudio(url);
      if (!volumeSettable) Object.defineProperty(audio, "volume", { get: () => 1, set: () => {} });
      return audio;
    },
    createObjectURL: () => "blob:1",
    revokeObjectURL: () => {},
    randomUUID: () => `id-${++ids}`,
    storage: { getItem: (k) => items.get(k) ?? null, setItem: (k, v) => items.set(k, v) },
    console: Object.fromEntries(["debug", "info", "warn", "error"].map((level) => [level, (line) => lines.push(line)])),
  };
  return { platform, sockets, fetched, items, lines };
}

/** A client over the fake platform, recording every state it hands out. */
function rig(options = {}) {
  const fakes = fakePlatform(options);
  Object.assign(fakes.platform, options.platform);
  const states = [];
  const client = createClient({ bridgeUrl: BRIDGE, platform: fakes.platform, onState: (s) => states.push(s), ...options.client });
  return { client, states, ...fakes };
}

const frame = (type, payload, turn) => JSON.stringify({ v: PROTOCOL_VERSION, type, turn, payload });

/** Open the socket and have the bridge say it is ready. */
function connectReady({ client, sockets }) {
  client.start();
  sockets[0].open();
  sockets[0].receive(frame("hello.ack", { ready: true }));
  return sockets[0];
}

const sentTypes = (socket) => socket.sent.filter((d) => typeof d === "string").map((d) => JSON.parse(d));

test("bridgeEndpoints_https_givesWssSocketAndHttpsApi", () => {
  const { ws, http } = bridgeEndpoints("https://bridge.example.ts.net");

  assert.equal(ws, "wss://bridge.example.ts.net/ws");
  assert.equal(http("/api/sessions"), "https://bridge.example.ts.net/api/sessions");
});

test("bridgeEndpoints_httpWithPortAndPath_keepsThePortIgnoresThePath", () => {
  const { ws, http } = bridgeEndpoints("http://localhost:8765/some/page.html");

  assert.equal(ws, "ws://localhost:8765/ws");
  assert.equal(http("/api/sessions/a%20b/turns"), "http://localhost:8765/api/sessions/a%20b/turns");
});

test("bridgeEndpoints_notHttp_throws", () => {
  assert.throws(() => bridgeEndpoints("ws://bridge.example"), TypeError);
  assert.throws(() => bridgeEndpoints("not a url"), TypeError);
});

test("createClient_beforeStart_neitherConnectsNorDispatches", () => {
  const { states, sockets } = rig({ client: { name: "Relay" } });

  assert.equal(sockets.length, 0);
  assert.equal(states.length, 0);
});

test("start_handsOverTheStartingStateOnce_thenConnectsToTheBridgesSocket", () => {
  const { client, states, sockets } = rig({ client: { name: "Relay" } });

  client.start();

  assert.equal(states.at(-1).name, "Relay");
  assert.equal(states.at(-1), client.controller.state);
  assert.deepEqual(sockets.map((s) => s.url), ["wss://bridge.example.ts.net/ws"]);
});

test("start_restoresTheListenersSavedSettings", () => {
  const { client } = rig({ saved: { volume: 40, micMuted: true, heardTurn: "t-9" } });

  client.start();

  assert.equal(client.controller.state.volume, 40);
  assert.equal(client.controller.state.micMuted, true);
  assert.equal(client.player.volume, 40);
});

test("start_volumeNotSettable_offersTheVoiceToggle", () => {
  const { client } = rig({ volumeSettable: false });

  client.start();

  assert.equal(client.controller.state.volumeControl, "toggle");
});

test("stateChanges_areSavedToTheGivenStorage", () => {
  const { client, items } = rig();
  client.start();

  client.controller.setVolume(25);

  assert.equal(JSON.parse(items.get(SAVED_KEY)).volume, 25);
});

test("bridgeReady_readsTheHistoryFromTheBridgesAddress", async () => {
  const fakes = rig();
  connectReady(fakes);
  await fakes.client.controller.historyLoading;

  assert.deepEqual(
    fakes.fetched.map((f) => f.url),
    ["https://bridge.example.ts.net/api/sessions", "https://bridge.example.ts.net/api/sessions/s-1/turns"],
  );
});

test("start_tellsTheBridgeWhichClientThePlatformSaysThisIs", () => {
  // The host's own facts, from its platform: the plug-in replaces them
  // (`clients/obsidian/src/platform.ts`), and the bridge then stamps every
  // client.log line of the connection with them.
  const identity = { client: "obsidian", client_version: "0.0.20" };
  const fakes = rig({ platform: { identity } });
  const socket = connectReady(fakes);

  const [hello] = sentTypes(socket);
  assert.deepEqual(hello.payload, { v: PROTOCOL_VERSION, ...identity });
});

test("browserPlatform_namesTheWebPageAndItsPlatform", () => {
  // The default identity, so a shell that builds its platform the ordinary
  // way says who it is without doing anything.
  const identity = core.browserPlatform({ navigator: { userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X)" } }).identity;

  assert.deepEqual(identity, { client: "web", os: "ios/26" });
});

test("sendText_beginsATurnWithThePlatformsId", () => {
  const fakes = rig();
  const socket = connectReady(fakes);

  fakes.client.controller.sendText("hello");

  const begin = sentTypes(socket).find((m) => m.type === "turn.begin");
  assert.equal(begin.turn, "id-1");
  assert.equal(begin.payload.text, "hello");
});

test("warnings_goToTheConsoleAndToTheBridgeLog", () => {
  const fakes = rig();
  const socket = connectReady(fakes);

  fakes.client.log("warn", "web.app.example.failed", { code: "x" });

  assert.ok(fakes.lines.some((line) => JSON.parse(line).event === "web.app.example.failed"));
  // The last one: every user action ships too, and connecting logs one
  // (`web.app.skills.requested`, a milestone in `diagnostics.js`).
  const shipped = sentTypes(socket).findLast((m) => m.type === "client.log");
  assert.equal(shipped.payload.event, "app.example.failed"); // the bridge adds its own prefix
});

test("onSegment_hearsWhichSegmentStartedAndThePlayer", () => {
  const heard = [];
  const fakes = rig({ client: { onSegment: (segment, player) => heard.push([segment, player]) } });

  fakes.client.player.onSegment(0);

  assert.deepEqual(heard, [[0, fakes.client.player]]);
  assert.equal(fakes.client.controller.state.playingSegment, 0);
});

test("close_closesTheSocketForGood", () => {
  const fakes = rig();
  connectReady(fakes);

  fakes.client.close();

  assert.equal(fakes.sockets[0].closed, true);
  assert.equal(fakes.client.controller.state.connection, "closed");
});

test("publicApi_exportsWhatAShellNeeds", () => {
  for (const name of [
    "createClient",
    "browserPlatform",
    "bridgeEndpoints",
    "Controller",
    "voicePhase",
    "mainAction",
    "replayableReply",
    "initialState",
    "PROTOCOL_VERSION",
    "MicError",
  ]) {
    assert.ok(name in core, name);
  }
});


test("createClient_default_buffersCompleteReplyAndKeepsTextVisibleWhilePreparing", () => {
  const fakes = rig();
  const socket = connectReady(fakes);
  const { client } = fakes;
  client.controller.sendText("Please give a complete answer.");
  const turn = client.controller.state.turn;
  socket.receive(frame("reply.final", { text: "A complete spoken answer." }, turn));
  socket.receive(frame("reply.segment", { segment: 0, text: "A complete spoken answer." }, turn));
  socket.receive(encodeAudioFrame(
    { turn, seq: 0, final: false, segment: 0, segment_final: true }, new Uint8Array([1, 2]),
  ));
  assert.equal(client.controller.state.answered, true);
  assert.equal(core.voicePhase(client.controller.state), "preparing");
  assert.equal(client.player.next, 0);
  assert.equal(client.controller.state.playingSegment, null);
  socket.receive(encodeAudioFrame({ turn, seq: 1, final: true }, new Uint8Array()));
  assert.equal(client.player.next, 1);
  assert.equal(core.voicePhase(client.controller.state), "speaking");
  assert.equal(client.controller.state.playingSegment, 0);
  client.player.audio.onended();
  client.close();
});
