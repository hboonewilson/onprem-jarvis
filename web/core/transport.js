/**
 * Browser <-> bridge transport: the WebSocket client.
 *
 * Framing lives in `wire.js` (re-exported here). The bridge sends a
 * `heartbeat` every 10 s; any frame shows the connection is alive, and after
 * `STALE_MS` without one the socket is given up and reopened, rather than
 * waiting minutes for the operating system to notice a dead network path.
 */

import {
  decodeAudioFrame,
  encodeAttachmentFrame,
  encodeAudioFrame,
  encodeControl,
  parseControl,
  PROTOCOL_VERSION,
  ProtocolError,
  ProtocolVersionError,
} from "./wire.js";

export {
  decodeAudioFrame,
  encodeAttachmentFrame,
  encodeAudioFrame,
  encodeControl,
  MAX_HEADER_BYTES,
  parseControl,
  PROTOCOL_VERSION,
  ProtocolError,
  ProtocolVersionError,
} from "./wire.js";

export const BASE_BACKOFF_MS = 500;
export const MAX_BACKOFF_MS = 10_000;
/** Silence after which the connection counts as dead: two and a half heartbeats. */
export const STALE_MS = 25_000;

const SOCKET_OPEN = 1;

/**
 * Reconnect delay for a given consecutive-failure count.
 *
 * @param {number} attempt Failures since the last successful open, from 0.
 * @returns {number} Milliseconds, capped at MAX_BACKOFF_MS.
 */
export function backoffDelay(attempt) {
  return Math.min(BASE_BACKOFF_MS * 2 ** attempt, MAX_BACKOFF_MS);
}

/**
 * WebSocket client: handshake, dispatch, and reconnect with backoff.
 *
 * Connection status goes `connecting` -> `open`, then `reconnecting` on an
 * unexpected close, or `closed` after `close()`. Collaborators are injected so
 * the whole lifecycle runs under test with a fake socket and fake timers.
 */
export class Transport {
  /**
   * @param {object} deps
   * @param {string} deps.url WebSocket URL.
   * @param {(url: string) => WebSocket} deps.createSocket Socket factory.
   * @param {(fn: Function, ms: number) => any} deps.setTimer
   * @param {(id: any) => void} deps.clearTimer
   * @param {(level: string, event: string, fields?: object) => void} deps.log
   * @param {(message: object) => void} deps.onMessage Validated control frames.
   * @param {(header: object, payload: Uint8Array) => void} deps.onAudio Decoded audio frames.
   * @param {(status: string) => void} deps.onConnection Status changes.
   * @param {(peerVersion: number|undefined) => void} [deps.onStale] The peer
   *   speaks another protocol version, so this bundle cannot talk to it.
   * @param {object} [deps.identity] Which client this is, sent with every
   *   `hello` (`identity.js`). The bridge keeps it per connection, so it is
   *   sent again on every reconnect, not only the first one.
   */
  constructor({ url, createSocket, setTimer, clearTimer, log, onMessage, onAudio, onConnection, onStale, identity }) {
    Object.assign(this, { url, createSocket, setTimer, clearTimer, log, onMessage, onAudio, onConnection });
    this.onStale = onStale ?? (() => {});
    this.identity = identity ?? {};
    this.socket = null;
    this.attempt = 0;
    this.timer = null;
    this.watchdog = null;
    this.stopped = false;
  }

  /** Open the socket. Reconnects on its own until `close()` is called. */
  connect() {
    this.stopped = false;
    this.timer = null;
    const socket = this.createSocket(this.url);
    socket.binaryType = "arraybuffer";
    this.socket = socket;
    const current = (handler) => (event) => socket === this.socket && handler(event);
    socket.onopen = current(() => this.handleOpen());
    socket.onmessage = current((event) => this.handleFrame(event.data));
    socket.onclose = current((event) => this.handleClose(event));
    this.onConnection("connecting");
  }

  /**
   * Send a control frame.
   *
   * @returns {boolean} False, and a logged drop, if the socket is not open.
   */
  send(type, payload, envelope = {}) {
    return this.write(encodeControl(type, payload, envelope), { type });
  }

  /**
   * Send one audio chunk as a binary frame.
   *
   * @returns {boolean} False, and a logged drop, if the socket is not open.
   */
  sendAudio(header, bytes) {
    return this.write(encodeAudioFrame(header, bytes), { type: "audio.chunk", seq: header.seq });
  }

  /**
   * Send one chunk of an attachment as a binary frame.
   *
   * @returns {boolean} False, and a logged drop, if the socket is not open.
   */
  sendAttachment(header, bytes) {
    return this.write(encodeAttachmentFrame(header, bytes), {
      type: "attachment.chunk",
      seq: header.seq,
    });
  }

  /** Close for good: no reconnect. */
  close() {
    this.stopped = true;
    this.stopWatchdog();
    if (this.timer !== null) this.clearTimer(this.timer);
    this.timer = null;
    this.socket?.close();
    this.onConnection("closed");
  }

  write(data, fields) {
    if (this.socket?.readyState !== SOCKET_OPEN) {
      this.log("warn", "web.transport.send.dropped", fields);
      return false;
    }
    this.socket.send(data);
    return true;
  }

  handleOpen() {
    this.attempt = 0;
    this.armWatchdog();
    this.log("info", "web.transport.connection.opened", { url: this.url });
    this.onConnection("open");
    // Who we are travels here and nowhere else: a field on each event would
    // spend one of the few `client.log` slots (protocol v12, `identity.js`).
    this.send("hello", { v: PROTOCOL_VERSION, ...this.identity });
  }

  handleFrame(data) {
    this.armWatchdog(); // any frame shows the connection is alive
    try {
      if (typeof data === "string") {
        const message = parseControl(data);
        if (message.type !== "heartbeat") this.onMessage(message);
      } else {
        const { header, payload } = decodeAudioFrame(data);
        this.onAudio(header, payload);
      }
    } catch (error) {
      if (!(error instanceof ProtocolError)) throw error;
      this.log("warn", "web.transport.frame.rejected", { reason: error.message });
      // Nothing the bridge sends can reach a page of the wrong version, this
      // error included, so the page is the only side that can act on it.
      if (error instanceof ProtocolVersionError) this.onStale(error.peerVersion);
    }
  }

  handleClose(event) {
    this.stopWatchdog();
    if (this.stopped) return;
    const delayMs = backoffDelay(this.attempt);
    this.attempt += 1;
    this.log("warn", "web.transport.connection.lost", { code: event.code, retry_in_ms: delayMs });
    this.onConnection("reconnecting");
    this.timer = this.setTimer(() => this.connect(), delayMs);
  }

  /** (Re)start the countdown to giving the connection up. */
  armWatchdog() {
    this.stopWatchdog();
    this.watchdog = this.setTimer(() => this.handleStale(), STALE_MS);
  }

  stopWatchdog() {
    if (this.watchdog !== null) this.clearTimer(this.watchdog);
    this.watchdog = null;
  }

  /** Nothing for STALE_MS, not even a heartbeat: the path is dead. Drop it and reconnect now. */
  handleStale() {
    this.watchdog = null;
    const socket = this.socket;
    this.socket = null; // its late events are ignored from here on
    this.log("warn", "web.transport.connection.stale", { ms: STALE_MS });
    socket?.close();
    this.handleClose({ code: 4000 });
  }
}
