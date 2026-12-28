import assert from "node:assert/strict";
import { test } from "node:test";

import {
  MAX_BACKOFF_MS,
  PROTOCOL_VERSION,
  Transport,
  backoffDelay,
  decodeAudioFrame,
  encodeAudioFrame,
} from "../../../../web/core/transport.js";
import { FakeSocket, manualTimers, recordingLog } from "../helpers.mjs";

function setup({ identity } = {}) {
  const sockets = [];
  const timers = manualTimers();
  const log = recordingLog();
  const seen = { messages: [], audio: [], connection: [], stale: [] };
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
    onAudio: (header, payload) => seen.audio.push({ header, payload }),
    onConnection: (status) => seen.connection.push(status),
    onStale: (peerVersion) => seen.stale.push(peerVersion),
    identity,
  });
  return { transport, sockets, timers, log, seen };
}

test("backoffDelay_growsExponentiallyFromHalfASecond", () => {
  assert.deepEqual([0, 1, 2, 3].map(backoffDelay), [500, 1000, 2000, 4000]);
});

test("backoffDelay_largeAttempt_isCappedAtMax", () => {
  assert.equal(backoffDelay(40), MAX_BACKOFF_MS);
});

test("connect_opens_reportsOpenAndSendsHello", () => {
  const { transport, sockets, seen } = setup();

  transport.connect();
  sockets[0].open();

  assert.deepEqual(seen.connection, ["connecting", "open"]);
  assert.deepEqual(sockets[0].sentJson(), [{ v: PROTOCOL_VERSION, type: "hello", payload: { v: PROTOCOL_VERSION } }]);
});

test("connect_withAnIdentity_sendsItWithTheVersionInHello", () => {
  // Once per connection, so the bridge can stamp every later client.log line
  // without a field on each event (protocol v12).
  const identity = { client: "obsidian", client_version: "0.0.20", host: "obsidian/1.15.1", os: "ios/26" };
  const { transport, sockets } = setup({ identity });

  transport.connect();
  sockets[0].open();

  assert.deepEqual(sockets[0].sentJson()[0].payload, { v: PROTOCOL_VERSION, ...identity });
});

test("reconnect_saysWhoWeAreAgain", () => {
  // The bridge holds the identity per connection, so a reconnected client
  // that stayed quiet about it would log unstamped lines for the rest of the
  // session.
  const { transport, sockets, timers } = setup({ identity: { client: "web" } });
  transport.connect();
  sockets[0].open();
  sockets[0].drop();
  timers.runAll();
  sockets[1].open();

  assert.deepEqual(sockets[1].sentJson()[0].payload, { v: PROTOCOL_VERSION, client: "web" });
});

test("connect_setsBinaryTypeToArrayBuffer", () => {
  const { transport, sockets } = setup();

  transport.connect();

  assert.equal(sockets[0].binaryType, "arraybuffer");
});

test("textFrame_valid_isDispatchedToOnMessage", () => {
  const { transport, sockets, seen } = setup();
  transport.connect();
  sockets[0].open();

  sockets[0].receive(JSON.stringify({ v: PROTOCOL_VERSION, type: "hello.ack", payload: { ready: true } }));

  assert.equal(seen.messages[0].type, "hello.ack");
});

test("textFrame_invalid_isDroppedAndLoggedWithoutClosing", () => {
  const { transport, sockets, seen, log } = setup();
  transport.connect();
  sockets[0].open();

  sockets[0].receive("not json");

  assert.equal(seen.messages.length, 0);
  assert.equal(sockets[0].closed, false);
  assert.equal(log.named("web.transport.frame.rejected")[0].level, "warn");
});

// A cached page and a rebuilt bridge are deaf to each other: every frame the
// bridge sends fails this page's version guard, including the error that would
// have explained it. Only the page itself can act, so it has to be told.
test("textFrame_fromANewerBridge_reportsStaleWithThatVersion", () => {
  const { transport, sockets, seen } = setup();
  transport.connect();
  sockets[0].open();

  sockets[0].receive(JSON.stringify({ v: 99, type: "hello.ack", payload: { ready: true } }));

  assert.deepEqual(seen.stale, [99]);
  assert.equal(seen.messages.length, 0);
});

test("textFrame_malformedAtOurVersion_doesNotReportStale", () => {
  const { transport, sockets, seen } = setup();
  transport.connect();
  sockets[0].open();

  sockets[0].receive("not json");

  assert.deepEqual(seen.stale, []);
});

test("binaryFrame_isDecodedAndDispatchedToOnAudio", () => {
  const { transport, sockets, seen } = setup();
  transport.connect();
  sockets[0].open();

  const frame = encodeAudioFrame({ turn: "t", seq: 2, final: false }, new Uint8Array([7]));
  sockets[0].receive(frame.buffer);

  assert.deepEqual(seen.audio[0].header, { turn: "t", seq: 2, final: false });
  assert.deepEqual([...seen.audio[0].payload], [7]);
});

test("binaryFrame_corrupt_isDroppedAndLogged", () => {
  const { transport, sockets, seen, log } = setup();
  transport.connect();
  sockets[0].open();

  sockets[0].receive(new Uint8Array([0]).buffer);

  assert.equal(seen.audio.length, 0);
  assert.equal(log.named("web.transport.frame.rejected").length, 1);
});

test("send_whenOpen_writesEnvelopeAndReturnsTrue", () => {
  const { transport, sockets } = setup();
  transport.connect();
  sockets[0].open();

  const ok = transport.send("turn.abort", {}, { turn: "t-1" });

  assert.equal(ok, true);
  assert.deepEqual(sockets[0].sentJson().at(-1), { v: PROTOCOL_VERSION, type: "turn.abort", turn: "t-1", payload: {} });
});

test("send_whenNotOpen_returnsFalseAndLogsDrop", () => {
  const { transport, log } = setup();
  transport.connect();

  const ok = transport.send("turn.abort", {}, { turn: "t-1" });

  assert.equal(ok, false);
  assert.equal(log.named("web.transport.send.dropped").length, 1);
});

test("sendAudio_whenOpen_writesBinaryFrame", () => {
  const { transport, sockets } = setup();
  transport.connect();
  sockets[0].open();

  transport.sendAudio({ turn: "t", seq: 0, final: true, mime: "audio/mp4" }, new Uint8Array([1]));

  const { header } = decodeAudioFrame(sockets[0].sent.at(-1));
  assert.equal(header.mime, "audio/mp4");
});

test("sendAudio_whenNotOpen_returnsFalse", () => {
  const { transport } = setup();

  assert.equal(transport.sendAudio({ turn: "t", seq: 0, final: true }, new Uint8Array()), false);
});

test("unexpectedClose_reportsReconnectingAndSchedulesBackoff", () => {
  const { transport, sockets, timers, seen } = setup();
  transport.connect();
  sockets[0].open();

  sockets[0].drop();

  assert.equal(seen.connection.at(-1), "reconnecting");
  assert.deepEqual(timers.delays(), [500]);
});

test("unexpectedClose_logsWarning", () => {
  const { transport, sockets, log } = setup();
  transport.connect();
  sockets[0].open();

  sockets[0].drop();

  assert.equal(log.named("web.transport.connection.lost")[0].level, "warn");
});

test("reconnect_afterBackoff_opensNewSocketAndSendsHelloAgain", () => {
  const { transport, sockets, timers } = setup();
  transport.connect();
  sockets[0].open();
  sockets[0].drop();

  timers.runAll();
  sockets[1].open();

  assert.equal(sockets.length, 2);
  assert.equal(sockets[1].sentJson()[0].type, "hello");
});

test("reconnect_repeatedFailures_backOffFurther", () => {
  const { transport, sockets, timers } = setup();
  transport.connect();
  sockets[0].drop();
  timers.runAll();

  sockets[1].drop();

  assert.deepEqual(timers.delays(), [1000]);
});

test("reconnect_successfulOpen_resetsBackoff", () => {
  const { transport, sockets, timers } = setup();
  transport.connect();
  sockets[0].drop();
  timers.runAll();
  sockets[1].open();

  sockets[1].drop();

  assert.deepEqual(timers.delays(), [500]);
});

test("close_byCaller_doesNotReconnect", () => {
  const { transport, sockets, timers, seen } = setup();
  transport.connect();
  sockets[0].open();

  transport.close();
  sockets[0].drop();

  assert.deepEqual(timers.delays(), []);
  assert.equal(seen.connection.at(-1), "closed");
});

test("close_whileReconnectPending_cancelsTheTimer", () => {
  const { transport, sockets, timers } = setup();
  transport.connect();
  sockets[0].drop();

  transport.close();

  assert.deepEqual(timers.delays(), []);
});

test("staleSocket_eventsAfterReplacement_areIgnored", () => {
  const { transport, sockets, timers, seen } = setup();
  transport.connect();
  sockets[0].drop();
  timers.runAll();

  sockets[0].receive(JSON.stringify({ v: PROTOCOL_VERSION, type: "hello.ack", payload: { ready: true } }));

  assert.equal(seen.messages.length, 0);
});
