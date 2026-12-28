// Fakes for Controller tests: transport, mic and player, all driven by the test.

import { Controller } from "../../../../web/core/controller.js";
import { recordingLog } from "../helpers.mjs";

export class FakeTransport {
  open = true;
  sent = [];
  audio = [];
  attachments = [];
  closed = false;

  send(type, payload, envelope = {}) {
    // As the real transport does: unset fields never reach the wire.
    payload = Object.fromEntries(Object.entries(payload).filter(([, v]) => v !== undefined));
    if (this.open) this.sent.push({ type, payload, ...envelope });
    return this.open;
  }

  sendAudio(header, bytes) {
    if (this.open) this.audio.push({ header, bytes });
    return this.open;
  }

  sendAttachment(header, bytes) {
    if (this.open) this.attachments.push({ header, bytes });
    return this.open;
  }

  close() {
    this.closed = true;
  }
}

export class FakeMic {
  recording = false;
  stalled = false;
  acquireError = null;
  calls = [];

  /**
   * @param {string[]} order Shared with the player, so a test can assert that
   *   playback starts after the mic stops rather than during the recording.
   */
  constructor(order = []) {
    this.order = order;
  }

  async acquire() {
    this.calls.push("acquire");
    if (this.acquireError) throw this.acquireError;
  }

  record(onChunk) {
    this.calls.push("record");
    this.recording = true;
    this.onChunk = onChunk;
  }

  async stop() {
    this.calls.push("stop");
    this.order.push("mic.stop");
    this.recording = false;
    this.onChunk({ seq: 0, final: true, mime: "audio/mp4", bytes: new Uint8Array(), stalled: this.stalled });
  }

  async cancel() {
    this.calls.push("cancel");
    this.recording = false;
  }

  setMuted(muted) {
    this.muted = muted;
  }
}

export class FakePlayer {
  calls = [];
  volume = 100;

  turn = null;

  /** @param {string[]} order Shared with the mic; see `FakeMic`. */
  constructor(order = []) {
    this.order = order;
  }

  beginTurn(turn) {
    this.calls.push(["beginTurn", turn]);
    this.turn = turn;
  }

  accept(header) {
    this.calls.push(["accept", header.seq]);
  }

  stop() {
    this.calls.push(["stop"]);
  }

  unlock() {
    this.calls.push(["unlock"]);
    this.order.push("player.unlock");
  }

  replay() {
    this.calls.push(["replay"]);
    return this.replayable ?? true;
  }

  setVolume(volume) {
    this.volume = volume;
  }
}

/** A history API with nothing in it yet. */
export class EmptyHistory {
  async sessions() {
    return { current: "agent:main:voice", sessions: [] };
  }

  async turns(key) {
    return { key, turns: [] };
  }
}

/** A Controller wired to fakes, connected and ready. */
export function appRig({ history = new EmptyHistory() } = {}) {
  const transport = new FakeTransport();
  // One list both fakes append to, because the fault this guards is an
  // ordering one: playback must not start inside the capture window.
  const order = [];
  const mic = new FakeMic(order);
  const player = new FakePlayer(order);
  const states = [];
  const log = recordingLog();
  // Counted rather than a fixed list, so a test may take as many turns as it
  // needs; the first three are still t-1, t-2, t-3.
  let ids = 0;
  const page = { hides: 0 };
  const controller = new Controller({
    transport,
    mic,
    player,
    newTurnId: () => `t-${++ids}`,
    page,
    history,
    log,
    onState: (s) => states.push(s),
  });
  controller.onConnection("open");
  controller.onServerMessage({ type: "hello.ack", turn: null, seq: null, payload: { ready: true } });
  transport.sent.length = 0; // the skills.list sent on connecting; app_context.test.mjs covers it
  return { controller, transport, mic, player, order, page, states, log };
}
