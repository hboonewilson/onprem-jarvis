// A dead connection is noticed in seconds: the bridge sends `heartbeat` every
// 10 s, any frame shows the socket is alive, and STALE_MS of silence reopens it.

import assert from "node:assert/strict";
import { test } from "node:test";

import { PROTOCOL_VERSION, STALE_MS, Transport } from "../../../../web/core/transport.js";
import { FakeSocket, manualTimers, recordingLog } from "../helpers.mjs";

const HEARTBEAT = JSON.stringify({ v: PROTOCOL_VERSION, type: "heartbeat", payload: {} });

function setup() {
  const sockets = [];
  const timers = manualTimers();
  const log = recordingLog();
  const seen = { messages: [], connection: [] };
  const transport = new Transport({
    url: "wss://example/ws",
    createSocket: (url) => {
      const socket = new FakeSocket(url);
      sockets.push(socket);
      return socket;
    },
    setTimer: timers.setTimer,
    clearTimer: timers.clearTimer,
    log,
    onMessage: (m) => seen.messages.push(m),
    onAudio: () => {},
    onConnection: (status) => seen.connection.push(status),
  });
  transport.connect();
  sockets[0].open();
  return { transport, sockets, timers, log, seen };
}

test("open_startsTheWatchdog", () => {
  const { timers } = setup();

  assert.deepEqual(timers.delays(), [STALE_MS]);
});

test("everyFrame_restartsTheWatchdogRatherThanAddingOne", () => {
  const { sockets, timers } = setup();

  sockets[0].receive(HEARTBEAT);
  sockets[0].receive(JSON.stringify({ v: PROTOCOL_VERSION, type: "hello.ack", payload: { ready: true } }));

  assert.deepEqual(timers.delays(), [STALE_MS]);
});

test("heartbeat_isConsumedByTheTransport", () => {
  const { sockets, seen } = setup();

  sockets[0].receive(HEARTBEAT);

  assert.deepEqual(seen.messages, []);
});

test("silence_givesTheSocketUpAndReconnectsAtOnce", () => {
  const { sockets, timers, log, seen } = setup();

  timers.runAll(); // STALE_MS of nothing

  assert.equal(sockets[0].closed, true);
  assert.equal(seen.connection.at(-1), "reconnecting");
  assert.equal(log.named("web.transport.connection.stale").length, 1);
  assert.deepEqual(timers.delays(), [500], "only the reconnect is pending");
});

test("silence_thenTheOldSocketsLateEvents_areIgnored", () => {
  const { sockets, timers, seen } = setup();
  timers.runAll();

  sockets[0].drop();
  sockets[0].receive(HEARTBEAT);

  assert.equal(seen.connection.filter((s) => s === "reconnecting").length, 1);
});

test("silence_thenReconnect_opensAFreshSocket", () => {
  const { sockets, timers } = setup();
  timers.runAll();

  timers.runAll();
  sockets[1].open();

  assert.equal(sockets.length, 2);
  assert.deepEqual(sockets[1].sentJson().map((m) => m.type), ["hello"]);
});

test("aDroppedSocket_hasNoWatchdogLeft", () => {
  const { sockets, timers } = setup();

  sockets[0].drop();

  assert.deepEqual(timers.delays(), [500]);
});

test("close_stopsTheWatchdog", () => {
  const { transport, timers } = setup();

  transport.close();

  assert.deepEqual(timers.delays(), []);
});
