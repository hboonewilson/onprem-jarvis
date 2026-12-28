/**
 * Microphone capture for tap-to-talk / tap-to-send.
 *
 * `acquire()` asks for the mic, `record()` streams chunks while the user
 * talks, `stop()` (the send tap) flushes the rest and ends with an empty
 * `final` chunk. Every chunk carries the MIME type the browser actually
 * produced: iOS WebKit gives mp4/AAC, not webm/opus, and Chrome on iOS is
 * WebKit, so nothing here assumes a format.
 */

export const DEFAULT_TIMESLICE_MS = 250;
/**
 * A recording that delivered less than one chunk per this many ms stalled.
 * Recorders emit a chunk every timeslice (iOS about once a second); after the
 * page was backgrounded, iOS can capture ~0.5 s and then nothing while the
 * track still reports live (docs/tech-debt.md).
 */
export const STALL_MS_PER_CHUNK = 2000;
/**
 * How often a recording in progress is checked against that rule.
 *
 * A stall starts at once — the bridge log holds nothing but recordings that
 * delivered 1-2 chunks and then stopped, whatever their length — but the rule
 * cannot tell a 2-chunk stall from a slow start before about 4 s. Checking at
 * 5 s costs the listener five seconds instead of the whole dictation; one ran
 * 40 s and sent no bytes at all (docs/tech-debt.md, 2026-11-17).
 */
export const STALL_WATCH_MS = 5000;
/**
 * A recording that captured fewer than this many bytes per second heard
 * silence, whatever its chunk rate.
 *
 * The chunk rule above cannot judge a short clip: three chunks need more than
 * six seconds before their rate looks wrong, so a dead three-second clip
 * passes it. On 2026-11-29 six such clips in a row reached Whisper at 0.4-3.6
 * KB/s and came back as "Thank you" (docs/tech-debt.md). Healthy clips in the
 * bridge log run 18-25 KB/s, and the worst real speech ever logged was 12.1
 * KB/s, so this sits in the gap with margin on both sides.
 */
export const SILENT_BYTES_PER_S = 8192;
/**
 * The byte rule needs this much recording before it means anything.
 *
 * A tap too quick to have captured a word is the user's doing, not a fault,
 * and reporting it as one would be noise.
 */
export const MIN_JUDGED_MS = 1000;

/**
 * Constraints for a second try, after a host has delivered nothing.
 *
 * A WebKit report has turning the browser's audio processing off fixing a
 * capture that otherwise arrived broken, so a stalled host is worth one try
 * without it. It is not the default: the processing is wanted wherever
 * capture works, echo cancellation especially, because the phone plays the
 * reply through the same speaker the microphone is listening on.
 */
export const RELAXED_AUDIO = Object.freeze({
  autoGainControl: false,
  echoCancellation: false,
  noiseSuppression: false,
});

/** Capture failed. `code` matches the protocol's error-code style. */
export class MicError extends Error {
  name = "MicError";

  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

const ACQUIRE_FAILURES = {
  NotAllowedError: ["mic_denied", "Microphone permission was denied. Allow it in the browser's site settings and tap again."],
  SecurityError: ["mic_denied", "The browser blocked the microphone for this page. Allow it in site settings and tap again."],
  NotFoundError: ["mic_not_found", "No microphone was found. Connect one and tap again."],
};

/**
 * The MIME type to report for a recording.
 *
 * @param {string} recorderMime `MediaRecorder.mimeType`, often with codecs.
 * @param {string} blobType The chunk Blob's `type`.
 * @returns {string|undefined} What the browser said, or undefined if it said
 *   nothing; never a guess.
 */
export function reportedMime(recorderMime, blobType) {
  return recorderMime || blobType || undefined;
}

/** One microphone, one recording at a time. */
export class Mic {
  /**
   * @param {object} deps
   * @param {((constraints: object) => Promise<MediaStream>)|undefined} deps.getUserMedia
   *   Undefined outside a secure context, where browsers hide `mediaDevices`.
   * @param {(stream: MediaStream) => MediaRecorder} deps.createRecorder
   * @param {(level: string, event: string, fields?: object) => void} deps.log
   * @param {(fn: () => void, ms: number) => unknown} deps.setTimer For the stall watch.
   * @param {(id: unknown) => void} deps.clearTimer
   * @param {number} [deps.timesliceMs] How often the recorder emits a chunk.
   * @param {() => number} [deps.now] Milliseconds, for the recording's length.
   * @param {number} [deps.stallWatchMs] How often a recording is checked for a stall.
   * @param {number} [deps.silentBytesPerS] Below this capture rate, the clip heard silence.
   * @param {{watch: (s: MediaStream) => void, stop: () => void, peak: number|null, rms: number|null}}
   *   [deps.level] Reads the stream's own loudness (`level.js`). Without it the
   *   readings log as null, which is not the same as silence.
   */
  constructor(deps) {
    const { getUserMedia, createRecorder, log, setTimer, clearTimer, level = null } = deps;
    const { timesliceMs = DEFAULT_TIMESLICE_MS, now = () => Date.now(), stallWatchMs = STALL_WATCH_MS } = deps;
    const { silentBytesPerS = SILENT_BYTES_PER_S } = deps;
    Object.assign(this, { getUserMedia, createRecorder, log, setTimer, clearTimer, timesliceMs, now, stallWatchMs });
    this.silentBytesPerS = silentBytesPerS;
    this.level = level;
    this.relaxed = false;
    this.watch = null;
    this.stream = null;
    this.recorder = null;
    this.finished = Promise.resolve();
    this.muted = false;
  }

  /**
   * Mute or unmute the microphone. A muted track records silence; a recording
   * in progress keeps going, so "Done talking" still sends what was heard.
   */
  setMuted(muted) {
    this.muted = muted;
    this.applyMute();
    this.log("info", "web.mic.muted", { muted });
  }

  applyMute() {
    for (const track of this.stream?.getTracks() ?? []) track.enabled = !this.muted;
  }

  /** True between `record()` and `stop()`/`cancel()`. */
  get recording() {
    return this.recorder !== null;
  }

  /**
   * Ask for the microphone. Call before `turn.begin`, so a refusal never
   * leaves the bridge holding an empty turn.
   *
   * @throws {MicError} `mic_insecure`, `mic_denied`, `mic_not_found` or `mic_unavailable`.
   */
  async acquire() {
    if (typeof this.getUserMedia !== "function") {
      throw new MicError(
        "mic_insecure",
        "The microphone needs a secure context. Open the page over HTTPS (tailscale serve) or on localhost.",
      );
    }
    try {
      this.stream = await this.getUserMedia({ audio: this.relaxed ? RELAXED_AUDIO : true });
      this.applyMute();
    } catch (error) {
      this.log("warn", "web.mic.acquire.failed", { error: error.name });
      const [code, message] = ACQUIRE_FAILURES[error.name] ?? [
        "mic_unavailable",
        `The microphone could not be opened (${error.name}). Close other apps using it and tap again.`,
      ];
      throw new MicError(code, message);
    }
  }

  /**
   * Start recording. Chunks are delivered strictly in seq order.
   *
   * @param {(chunk: {seq: number, final: boolean, mime: string|undefined, bytes: Uint8Array, stalled?: boolean}) => void} onChunk
   *   The final chunk carries `stalled`: the recording captured far less than its length.
   * @throws {MicError} If `acquire()` has not succeeded.
   */
  record(onChunk) {
    if (this.stream === null) throw new MicError("mic_not_acquired", "Call acquire() before record().");
    const recorder = this.createRecorder(this.stream);
    const stats = { seq: 0, bytes: 0, heard: 0, mime: undefined, started: this.now(), stalled: false };
    this.watchTrack();
    let chain = Promise.resolve();
    // Blob reads are async; chaining keeps delivery in seq order regardless.
    const deliver = (final, read, extra = {}) => {
      const seq = stats.seq++;
      chain = chain.then(async () => {
        const bytes = await read();
        if (this.recorder !== recorder) return;
        stats.bytes += bytes.length;
        onChunk({ seq, final, mime: stats.mime, bytes, ...extra });
      });
    };
    recorder.ondataavailable = ({ data }) => {
      if (data.size === 0) return;
      // Counted here, not in the chain: `data.size` is known at once, while
      // the chunk's bytes only arrive after an async read. The stall watch
      // runs between chunks and has to judge on what is known now.
      stats.heard += data.size;
      stats.mime = reportedMime(recorder.mimeType, data.type);
      deliver(false, async () => new Uint8Array(await data.arrayBuffer()));
    };
    let resolveFinished;
    this.finished = new Promise((resolve) => (resolveFinished = resolve));
    recorder.onstop = () => {
      stats.mime ??= reportedMime(recorder.mimeType, "");
      const ms = this.now() - stats.started;
      const stalled = stats.stalled || this.heardNothing(stats.seq, stats.heard, ms);
      if (stalled) this.relaxConstraints();
      deliver(true, async () => new Uint8Array(), { stalled });
      chain = chain.then(() => this.finish(recorder, stats)).finally(resolveFinished);
    };
    this.recorder = recorder;
    this.level?.watch(this.stream);
    recorder.start(this.timesliceMs);
    this.watchForStall(recorder, stats);
    this.log("info", "web.mic.recording.started", { mime: reportedMime(recorder.mimeType, "") });
  }

  /**
   * Did the recording capture nothing worth sending?
   *
   * Two rules, because each catches what the other misses. The chunk rule
   * catches a recorder that stopped delivering, however long it then ran. The
   * byte rule catches a recorder that delivers on time but carries silence,
   * which is the only rule that can judge a clip under six seconds.
   *
   * @param {number} chunks Chunks delivered, not counting the empty final one.
   * @param {number} heard Audio bytes the recorder handed over.
   * @param {number} ms How long the recording ran.
   * @returns {boolean} True if the clip should be abandoned rather than sent.
   */
  heardNothing(chunks, heard, ms) {
    if (chunks * STALL_MS_PER_CHUNK < ms) return true;
    if (ms < MIN_JUDGED_MS) return false;
    return heard / (ms / 1000) < this.silentBytesPerS;
  }

  /**
   * Stop a recording that has stopped capturing, rather than wait for the tap.
   *
   * `recorder.stop()` ends it the same way the tap does, so the final chunk
   * carries `stalled` and the app abandons the turn through one path.
   */
  watchForStall(recorder, stats) {
    this.watch = this.setTimer(() => {
      this.watch = null;
      if (this.recorder !== recorder) return;
      const ms = this.now() - stats.started;
      if (!this.heardNothing(stats.seq, stats.heard, ms)) {
        this.watchForStall(recorder, stats);
        return;
      }
      // Remembered rather than recomputed at `onstop`: stopping flushes one
      // more chunk, which can lift the ratio back over the line.
      stats.stalled = true;
      this.log("warn", "web.mic.recording.stalling", {
        chunks: stats.seq,
        bytes: stats.heard,
        ms,
        ...this.heard(),
      });
      recorder.stop();
    }, this.stallWatchMs);
  }

  /**
   * After a host has delivered nothing, ask the next recording for a raw
   * stream. Once per session: the second try either works or it does not.
   */
  relaxConstraints() {
    if (this.relaxed) return;
    this.relaxed = true;
    this.log("warn", "web.mic.constraints.relaxed", {});
  }

  /** Drop the stall watch: the recording is over, one way or another. */
  stopWatching() {
    if (this.watch === null) return;
    this.clearTimer(this.watch);
    this.watch = null;
  }

  /**
   * The send tap: stop recording and deliver the remaining chunks.
   *
   * @returns {Promise<void>} Resolves after the final chunk is delivered.
   */
  stop() {
    this.recorder?.stop();
    return this.finished;
  }

  /** Abandon the recording: nothing more is delivered, the mic is released. */
  async cancel() {
    const recorder = this.recorder;
    this.recorder = null;
    this.stopWatching();
    if (recorder?.state === "recording") recorder.stop();
    this.level?.stop();
    this.releaseStream();
    await this.finished;
  }

  finish(recorder, stats) {
    if (this.recorder !== recorder) return;
    this.recorder = null;
    this.stopWatching();
    const muted = this.track()?.muted ?? false;
    this.level?.stop();
    this.releaseStream();
    this.log("info", "web.mic.recording.stopped", {
      chunks: stats.seq,
      bytes: stats.bytes,
      mime: stats.mime,
      ms: this.now() - stats.started,
      // The track's own property, and our mute toggle. They differ: a track
      // we disabled reports `muted: false` while it delivers digital silence,
      // which hid a whole hypothesis on 2026-11-29 (docs/tech-debt.md).
      muted,
      app_muted: this.muted,
      ...this.heard(),
    });
  }

  /**
   * What the stream carried, for the log.
   *
   * @returns {{peak: number|null, rms: number|null}} Thousandths of full
   *   scale, or null where no analyser read the stream (`level.js`).
   */
  heard() {
    return { peak: this.level?.peak ?? null, rms: this.level?.rms ?? null };
  }

  track() {
    return this.stream?.getTracks()[0];
  }

  /**
   * Log the track's state now and as it changes. After the page has been in
   * the background, iOS can hand out a track that records almost nothing.
   */
  watchTrack() {
    const track = this.track();
    if (!track) return;
    this.log("info", "web.mic.track.checked", { state: track.readyState, muted: track.muted });
    track.onmute = () => this.log("warn", "web.mic.track.muted");
    track.onunmute = () => this.log("info", "web.mic.track.unmuted");
    track.onended = () => this.log("warn", "web.mic.track.ended");
  }

  releaseStream() {
    for (const track of this.stream?.getTracks() ?? []) {
      track.onmute = track.onunmute = track.onended = null;
      track.stop();
    }
    this.stream = null;
  }
}
