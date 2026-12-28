/**
 * Build a whole client in one call: the transport, mic, player, history and
 * controller, wired together, for any bridge and any platform.
 *
 * A shell (the web page, an editor plug-in) supplies two things: where the
 * bridge is, and a `platform` of the host's APIs. It then draws
 * `controller.state` and calls the controller's methods from its controls.
 * Nothing here touches a DOM, `window` or `location`.
 */

import { Controller } from "./controller.js";
import { shippingLog } from "./diagnostics.js";
import { HistoryClient } from "./history.js";
import { webIdentity } from "./identity.js";
import { Level } from "./level.js";
import { Mic } from "./mic.js";
import { Player, volumeIsSettable } from "./player.js";
import { SavedPage } from "./saved.js";
import { Transport } from "./transport.js";

/** The bridge's WebSocket path (`onprem_jarvis.bridge.server`). */
export const WS_PATH = "/ws";

/**
 * Samples per analyser read, about 46 ms at 44.1 kHz.
 *
 * Long enough to hold a whole syllable, so one read of speech never looks
 * like silence, and short enough that a read costs one small array.
 */
const ANALYSER_FFT_SIZE = 2048;

/**
 * Where to reach a bridge, from its address.
 *
 * @param {string} bridgeUrl The bridge's `http(s)://host[:port]`, as the page
 *   is served from. A path is ignored.
 * @returns {{ws: string, http: (path: string) => string}} The WebSocket URL,
 *   and the full URL of an HTTP API path such as `/api/sessions`.
 */
export function bridgeEndpoints(bridgeUrl) {
  const base = new URL(bridgeUrl);
  if (base.protocol !== "https:" && base.protocol !== "http:") {
    throw new TypeError(`The bridge URL must be http(s), not ${base.protocol}`);
  }
  const ws = new URL(WS_PATH, base);
  ws.protocol = base.protocol === "https:" ? "wss:" : "ws:";
  return { ws: ws.href, http: (path) => new URL(path, base).href };
}

/** Log lines as JSON on a console: `web.<module>.<noun>.<verb>` and its fields. */
export function consoleLog(console) {
  return (level, event, fields = {}) => console[level](JSON.stringify({ event, ...fields }));
}

/** Reading `sessionStorage` itself throws where site data is blocked. */
function sessionStorageOf(win) {
  try {
    return win.sessionStorage ?? undefined;
  } catch {
    return undefined;
  }
}

/**
 * The platform as a browser (or a browser-like host) provides it.
 *
 * A host whose HTTP or storage differs (an Obsidian plug-in's `requestUrl`)
 * spreads this and replaces those members.
 *
 * @param {Window} win
 * @returns {object} A `platform` for `createClient`.
 */
export function browserPlatform(win) {
  const devices = win.navigator?.mediaDevices;
  return {
    createSocket: (url) => new win.WebSocket(url),
    setTimer: (fn, ms) => win.setTimeout(fn, ms),
    clearTimer: (id) => win.clearTimeout(id),
    now: () => win.performance.now(),
    fetch: (url, init) => win.fetch(url, init),
    getUserMedia: devices?.getUserMedia?.bind(devices),
    createRecorder: (stream) => new win.MediaRecorder(stream),
    createAnalyser: (stream) => webAudioAnalyser(win, stream),
    createAudio: (url) => (url === undefined ? new win.Audio() : new win.Audio(url)),
    createObjectURL: (blob) => win.URL.createObjectURL(blob),
    revokeObjectURL: (url) => win.URL.revokeObjectURL(url),
    randomUUID: () => win.crypto.randomUUID(),
    storage: sessionStorageOf(win),
    console: win.console,
    identity: webIdentity(win),
  };
}

/**
 * Read a microphone stream's own loudness through Web Audio, for `Level`.
 *
 * Returns null where the host has no Web Audio, or where the graph cannot be
 * built. **A suspended context reads as an empty sample, never as zeros**:
 * iOS leaves a context suspended until a user gesture resumes it, and zeros
 * would log as "the microphone heard nothing", which is the fault this
 * measurement exists to identify (`level.js`).
 *
 * @param {Window} win
 * @param {MediaStream} stream
 * @returns {{read: () => Float32Array, close: () => void}|null}
 */
function webAudioAnalyser(win, stream) {
  const Context = win.AudioContext ?? win.webkitAudioContext;
  if (!Context) return null;
  let context;
  let source;
  try {
    context = new Context();
    source = context.createMediaStreamSource(stream);
  } catch {
    void context?.close();
    return null;
  }
  const analyser = context.createAnalyser();
  analyser.fftSize = ANALYSER_FFT_SIZE;
  source.connect(analyser);
  // Best effort: recording starts in a tap, which is where iOS allows this.
  void context.resume?.();
  const samples = new Float32Array(analyser.fftSize);
  const empty = new Float32Array(0);
  return {
    read: () => {
      if (context.state !== "running") return empty;
      analyser.getFloatTimeDomainData(samples);
      return samples;
    },
    close: () => {
      source.disconnect();
      void context.close();
    },
  };
}

/**
 * Build a client. Nothing is dispatched or connected until `start()`.
 *
 * @param {object} options
 * @param {string} options.bridgeUrl The bridge's `http(s)://host[:port]`.
 * @param {object} options.platform The host's APIs; `browserPlatform(window)`
 *   in a browser. Members:
 *   - `createSocket(url)`: a `WebSocket`.
 *   - `setTimer(fn, ms)`, `clearTimer(id)`, `now()`: timers and a clock in ms.
 *   - `fetch(url, init)`: resolves `{ok, status, json()}`.
 *   - `getUserMedia(constraints)` (optional: no voice without it) and
 *     `createRecorder(stream)`: a `MediaRecorder`.
 *   - `createAudio(url?)`: an audio element; `createObjectURL(blob)`,
 *     `revokeObjectURL(url)`.
 *   - `randomUUID()`: a new turn id.
 *   - `storage` (optional): a `Storage` for the listener's settings.
 *   - `console`: where log lines go.
 *   - `identity` (optional): which client this is, for `hello`
 *     (`identity.js`). A host that is not the web page replaces it:
 *     `clients/obsidian/src/platform.ts` names the plug-in and Obsidian.
 * @param {(state: object) => void} options.onState Called after every change,
 *   with the whole state (`state.js`). The shell draws it.
 * @param {string} [options.name] What to call the assistant; the bridge's name.
 * @param {{hides: number}} [options.page] A live count of times the host was
 *   backgrounded, reported with each turn.
 * @param {(peerVersion: number|undefined) => void} [options.onStale] The
 *   bridge speaks another protocol version.
 * @param {(segment: number, player: Player) => void} [options.onSegment] A
 *   reply segment started playing.
 * @returns {{controller: Controller, transport: Transport, player: Player, mic: Mic,
 *   log: Function, start: () => void, close: () => void}}
 */
export function createClient({ bridgeUrl, platform, onState, name, page = { hides: 0 }, onStale, onSegment }) {
  const endpoints = bridgeEndpoints(bridgeUrl);
  let controller;
  let transport;
  const log = shippingLog(consoleLog(platform.console), ({ turn, payload }) =>
    transport?.send("client.log", payload, { turn }),
  );
  const saved = new SavedPage({ storage: platform.storage, log });
  const player = new Player({
    createAudio: platform.createAudio,
    createObjectURL: platform.createObjectURL,
    revokeObjectURL: platform.revokeObjectURL,
    log,
    now: platform.now,
    onError: (error) => controller.onPlaybackError(error),
    onSpeaking: (speaking) => controller.onSpeaking(speaking),
    onSegment: (segment) => {
      controller.onSegment(segment);
      onSegment?.(segment, player);
    },
  });
  const mic = new Mic({
    getUserMedia: platform.getUserMedia,
    createRecorder: platform.createRecorder,
    setTimer: platform.setTimer,
    clearTimer: platform.clearTimer,
    log,
    level: new Level({
      createAnalyser: platform.createAnalyser ?? (() => null),
      setTimer: platform.setTimer,
      clearTimer: platform.clearTimer,
    }),
  });
  transport = new Transport({
    url: endpoints.ws,
    createSocket: platform.createSocket,
    setTimer: platform.setTimer,
    clearTimer: platform.clearTimer,
    log,
    onMessage: (message) => controller.onServerMessage(message),
    onAudio: (header, payload) => controller.onAudio(header, payload),
    onConnection: (status) => controller.onConnection(status),
    // The controller first, so every shell shows the listener something; then
    // the caller's own handler, which is how the page reloads itself.
    onStale: (peerVersion) => {
      controller.bridgeSpeaksAnotherVersion(peerVersion);
      onStale?.(peerVersion);
    },
    identity: platform.identity,
  });
  controller = new Controller({
    transport,
    mic,
    player,
    newTurnId: platform.randomUUID,
    history: new HistoryClient({ fetch: (path, init) => platform.fetch(endpoints.http(path), init), log }),
    page,
    log,
    onState: (state) => {
      saved.save(state);
      onState(state);
    },
  });
  return {
    controller,
    transport,
    player,
    mic,
    log,
    /**
     * Settle the starting state (the name, the volume control, the listener's
     * saved settings), hand it to `onState` once, then connect. Called after
     * the shell has built what its `onState` draws with.
     */
    start() {
      if (name !== undefined) controller.useName(name);
      if (!volumeIsSettable(platform.createAudio())) controller.useVolumeToggle();
      const restored = saved.load();
      if (restored) controller.restore(restored);
      onState(controller.state);
      transport.connect();
    },
    /** Disconnect for good, and stop any voice. */
    close() {
      transport.close();
      player.stop();
    },
  };
}
