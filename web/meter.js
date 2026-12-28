/**
 * The waveform's real levels: the mic's while you talk, the reply's while
 * Jarvis speaks (docs/plans/completed/plan-ui-overhaul.md, slice 3).
 *
 * Playback is never routed through Web Audio: iOS plays the reply through one
 * tap-unlocked audio element, and that path stays exactly as it is. Instead
 * each segment is decoded separately into a loudness curve, read at the
 * element's `currentTime`. The mic is read through an analyser on its stream,
 * in an `AudioContext` resumed inside the tap. Anything unsupported leaves the
 * decorative CSS animation in place.
 */

/** Levels per second, in the loudness curve and on screen. */
export const FPS = 30;
/** Bars never drop below this, so the waveform never vanishes. */
const MIN_SCALE = 0.06;
/** The mic's RMS is quiet; this brings speech up to most of the bar. */
const MIC_GAIN = 4;
const FFT_SIZE = 256;

const round2 = (x) => Math.round(x * 100) / 100;

/**
 * A signal's loudness, one RMS level per frame, scaled so the loudest is 1.
 *
 * @param {Float32Array} samples One channel, -1..1.
 * @param {number} sampleRate Samples per second.
 * @returns {number[]} Levels 0..1, `FPS` per second.
 */
export function envelope(samples, sampleRate) {
  const size = Math.max(1, Math.round(sampleRate / FPS));
  const levels = [];
  for (let start = 0; start < samples.length; start += size) {
    let sum = 0;
    const end = Math.min(samples.length, start + size);
    for (let i = start; i < end; i++) sum += samples[i] * samples[i];
    levels.push(Math.sqrt(sum / (end - start)));
  }
  const loudest = Math.max(0, ...levels);
  return levels.map((level) => (loudest > 0 ? level / loudest : 0));
}

/**
 * The mic's level from an analyser's time-domain bytes (128 is silence).
 *
 * @param {Uint8Array} bytes
 * @returns {number} 0..1
 */
export function rmsLevel(bytes) {
  let sum = 0;
  for (const byte of bytes) sum += ((byte - 128) / 128) ** 2;
  return Math.min(1, Math.sqrt(sum / bytes.length) * MIC_GAIN);
}

/**
 * Each bar's scale: the newest level in the middle, older ones further out,
 * each times the bar's own shape.
 *
 * @param {number[]} history Levels, newest first.
 * @param {number[]} shapes Each bar's height relative to the tallest, 0..1.
 * @returns {number[]}
 */
export function barScales(history, shapes) {
  const center = (shapes.length - 1) / 2;
  return shapes.map((shape, i) => {
    const level = history[Math.floor(Math.abs(i - center))] ?? 0;
    return Math.max(MIN_SCALE, round2(level * shape));
  });
}

/** Drives the waveform's bars from real audio, or leaves them decorative. */
export class Meter {
  /**
   * @param {object} deps
   * @param {{dataset: object}} deps.root Gets `data-meter="on"` while levels are live.
   * @param {Array<{style: CSSStyleDeclaration}>} deps.bars Each with its shape in `--h`.
   * @param {() => AudioContext|null} deps.createContext Null without Web Audio.
   * @param {(buffer: ArrayBuffer) => Promise<AudioBuffer>} deps.decode Decodes a segment's file.
   * @param {(fn: () => void) => number} deps.requestFrame
   * @param {(id: number) => void} deps.cancelFrame
   * @param {(level: string, event: string, fields?: object) => void} deps.log
   */
  constructor({ root, bars, createContext, decode, requestFrame, cancelFrame, log }) {
    Object.assign(this, { root, bars, createContext, decode, requestFrame, cancelFrame, log });
    this.shapes = bars.map((bar) => Number.parseFloat(bar.style.getPropertyValue("--h")) || 1);
    this.history = [];
    this.context = null;
    this.source = null;
    this.frame = null;
    this.warned = new Set();
  }

  /** Start the audio context. Call inside the user's tap: iOS starts it only then. */
  unlock() {
    try {
      this.context ??= this.createContext();
      if (this.context?.state === "suspended") void this.context.resume();
    } catch (error) {
      this.warnOnce("web.meter.context.failed", error);
    }
  }

  /** Follow the mic's level while recording from `stream`. */
  listen(stream) {
    this.stop();
    if (this.context?.state !== "running") return;
    const analyser = this.context.createAnalyser();
    analyser.fftSize = FFT_SIZE;
    this.source = this.context.createMediaStreamSource(stream);
    this.source.connect(analyser);
    const bytes = new Uint8Array(FFT_SIZE);
    this.run(() => {
      analyser.getByteTimeDomainData(bytes);
      return rmsLevel(bytes);
    });
  }

  /**
   * Follow a reply segment's loudness while `audio` plays it.
   *
   * @param {Blob} segment The segment's Ogg/Opus file, as the player plays it.
   * @param {{currentTime: number}} audio The element playing it.
   */
  async speak(segment, audio) {
    let levels;
    try {
      const decoded = await this.decode(await segment.arrayBuffer());
      levels = envelope(decoded.getChannelData(0), decoded.sampleRate);
    } catch (error) {
      this.warnOnce("web.meter.decode.failed", error);
      return;
    }
    this.stop();
    this.run(() => levels[Math.floor(audio.currentTime * FPS)] ?? 0);
  }

  /** Stop following levels; the decorative animation takes over again. */
  stop() {
    if (this.frame !== null) this.cancelFrame(this.frame);
    this.frame = null;
    if (this.source !== null) {
      this.source.disconnect();
      // A running context holding the mic can route iOS playback to the earpiece.
      void this.context?.suspend?.();
    }
    this.source = null;
    this.history = [];
    this.root.dataset.meter = "off";
    for (const bar of this.bars) bar.style.transform = "";
  }

  run(sample) {
    this.root.dataset.meter = "on";
    const depth = Math.ceil(this.bars.length / 2);
    const tick = () => {
      this.history = [sample(), ...this.history].slice(0, depth);
      const scales = barScales(this.history, this.shapes);
      this.bars.forEach((bar, i) => {
        bar.style.transform = `scaleY(${scales[i]})`;
      });
      this.frame = this.requestFrame(tick);
    };
    this.frame = this.requestFrame(tick);
  }

  warnOnce(event, error) {
    if (this.warned.has(event)) return;
    this.warned.add(event);
    this.log("warn", event, { error: error.name });
  }
}
