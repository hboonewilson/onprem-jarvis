// Shared fakes for the web unit tests. Hardware and network are never real here.

import { Player } from "../../../web/core/player.js";

/** Records structured log events so tests can assert on them, like caplog. */
export function recordingLog() {
  const events = [];
  const log = (level, event, fields = {}) => events.push({ level, event, fields });
  log.events = events;
  log.named = (name) => events.filter((e) => e.event === name);
  return log;
}

/** A WebSocket stand-in driven by the test. */
export class FakeSocket {
  static OPEN = 1;

  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.sent = [];
    this.closed = false;
  }

  send(data) {
    this.sent.push(data);
  }

  close() {
    this.closed = true;
    this.readyState = 3;
  }

  open() {
    this.readyState = FakeSocket.OPEN;
    this.onopen?.({});
  }

  receive(data) {
    this.onmessage?.({ data });
  }

  drop() {
    this.readyState = 3;
    this.onclose?.({ code: 1006 });
  }

  sentJson() {
    return this.sent.filter((d) => typeof d === "string").map((d) => JSON.parse(d));
  }
}

/** Manual timers: nothing fires until the test calls `runAll`. */
export function manualTimers() {
  const pending = new Map();
  let next = 1;
  return {
    setTimer: (fn, ms) => {
      const id = next++;
      pending.set(id, { fn, ms });
      return id;
    },
    clearTimer: (id) => pending.delete(id),
    delays: () => [...pending.values()].map((t) => t.ms),
    runAll: () => {
      const due = [...pending.values()];
      pending.clear();
      for (const t of due) t.fn();
    },
  };
}

/** An `HTMLAudioElement` stand-in; `play()` settles with `playResult`. */
export class FakeAudio {
  constructor(src, playResult = Promise.resolve()) {
    this.src = src;
    this.muted = false;
    this.volume = 1;
    this.paused = true;
    this.playResult = playResult;
    this.plays = 0;
    this.loads = 0;
  }

  /** The browser's own `removeAttribute`, for the only attribute we remove. */
  removeAttribute(name) {
    if (name === "src") this.src = "";
  }

  load() {
    this.loads += 1;
  }

  /** Playback of the loaded segment reached its end. */
  ended() {
    this.paused = true;
    this.onended?.();
  }

  play() {
    this.plays += 1;
    this.paused = false;
    return this.playResult;
  }

  pause() {
    this.paused = true;
  }
}

/** A `Player` wired to fakes, with everything it touched recorded. */
export function playerRig({ playResult, now = () => 0, onSegment, bufferUntilComplete } = {}) {
  const speaking = [];
  const audios = [];
  const blobs = [];
  const revoked = [];
  const errors = [];
  const log = recordingLog();
  const player = new Player({
    createAudio: (url) => {
      const audio = new FakeAudio(url, playResult);
      audios.push(audio);
      return audio;
    },
    createObjectURL: (blob) => {
      blobs.push(blob);
      return `blob:${blobs.length}`;
    },
    revokeObjectURL: (url) => revoked.push(url),
    log,
    now,
    onError: (error) => errors.push(error),
    onSpeaking: (value) => speaking.push(value),
    onSegment,
    bufferUntilComplete,
  });
  return { player, audios, blobs, revoked, errors, log, speaking };
}
