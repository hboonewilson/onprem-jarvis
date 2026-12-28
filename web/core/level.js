/**
 * What the microphone stream actually carries, measured off the stream itself.
 *
 * The recorder's byte count cannot tell a dead stream from a recorder that
 * drops good audio: both arrive as a near-empty clip (`mic.js`,
 * `SILENT_BYTES_PER_S`). Reading the stream's own level separates them, and it
 * is the only reading that can. On 2026-11-29 an hour of turns transcribed as
 * "Thank you" and the cause could not be named from the server's bytes alone
 * (docs/plans/active/plan-client-diagnostics.md).
 *
 * `web/meter.js` reads the mic the same way to draw the waveform, but it lives
 * in the page's shell, draws bars, and no other client bundles it. The
 * measurement belongs here, where every client shares it; the bars stay there.
 *
 * **A zero is not proof inside a WKWebView.** WebKit is reported not to route
 * a `getUserMedia` stream into the Web Audio graph the way Safari does, so an
 * analyser there can read silence from a healthy stream. In an iOS host such
 * as the Obsidian plug-in, read `peak` beside the recorder's byte count and
 * trust a zero only when both agree (docs/tech-debt.md, 2026-11-29). In a real
 * browser the reading stands on its own.
 */

/** `peak` and `rms` are thousandths of full scale, so they log as integers. */
export const FULL_SCALE = 1000;
/**
 * How often the stream is sampled while recording.
 *
 * One analyser read covers a few tens of milliseconds, so a slow sample can
 * fall between words and read silence from a healthy mic. 100 ms is far below
 * the length of a syllable and costs one small array per tick.
 */
export const SAMPLE_MS = 100;

/**
 * The loudest thing a stream carried, and how loud it was on average.
 *
 * Both readings are `null` until the stream has been read once. A zero would
 * be a lie: it reads as "the microphone heard nothing", which is the very
 * fault this class exists to identify.
 */
export class Level {
  /**
   * @param {object} deps
   * @param {(stream: MediaStream) => {read: () => Float32Array, close: () => void}|null}
   *   deps.createAnalyser Null where the host has no Web Audio, which is not a
   *   failure: the readings stay `null` and nothing else changes.
   * @param {(fn: () => void, ms: number) => unknown} deps.setTimer
   * @param {(id: unknown) => void} deps.clearTimer
   * @param {number} [deps.sampleMs] How often the stream is sampled.
   */
  constructor({ createAnalyser, setTimer, clearTimer, sampleMs = SAMPLE_MS }) {
    Object.assign(this, { createAnalyser, setTimer, clearTimer, sampleMs });
    this.analyser = null;
    this.timer = null;
    this.loudest = null;
    this.loudestRms = null;
  }

  /** The loudest sample seen, 0 to `FULL_SCALE`, or null if never read. */
  get peak() {
    return this.loudest;
  }

  /** The loudest window's RMS, 0 to `FULL_SCALE`, or null if never read. */
  get rms() {
    return this.loudestRms;
  }

  /**
   * Start measuring a recording's stream. Readings from the last recording are
   * dropped: a stale peak would hide a mic that has just gone quiet.
   *
   * @param {MediaStream} stream The stream being recorded.
   */
  watch(stream) {
    this.stop();
    this.loudest = null;
    this.loudestRms = null;
    this.analyser = this.createAnalyser(stream);
    if (this.analyser === null) return;
    this.sample();
  }

  /** Read the stream once, then arm the next read. */
  sample() {
    this.timer = this.setTimer(() => {
      this.timer = null;
      if (this.analyser === null) return;
      this.measure(this.analyser.read());
      this.sample();
    }, this.sampleMs);
  }

  /**
   * Fold one analyser read into the readings.
   *
   * @param {Float32Array} samples One channel, -1..1. An empty read means the
   *   host had nothing ready, which is not the same as silence and is ignored.
   */
  measure(samples) {
    if (samples.length === 0) return;
    let loudest = 0;
    let squares = 0;
    for (const sample of samples) {
      loudest = Math.max(loudest, Math.abs(sample));
      squares += sample * sample;
    }
    const rms = Math.sqrt(squares / samples.length);
    this.loudest = Math.max(this.loudest ?? 0, Math.round(loudest * FULL_SCALE));
    this.loudestRms = Math.max(this.loudestRms ?? 0, Math.round(rms * FULL_SCALE));
  }

  /** Stop measuring and release the analyser. The readings are kept, to log. */
  stop() {
    if (this.timer !== null) {
      this.clearTimer(this.timer);
      this.timer = null;
    }
    this.analyser?.close();
    this.analyser = null;
  }
}
