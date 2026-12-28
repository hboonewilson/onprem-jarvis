/**
 * Reply audio: reassemble `tts.chunk` frames into segments and play them in turn.
 *
 * Since protocol v3 a reply arrives as segments, about a sentence each, sent
 * as soon as the speech service renders them. Each segment is a complete
 * Ogg/Opus file split into chunks; chunks are ordered by seq, never arrival
 * order. By default playback waits for the complete reply, so the queue
 * cannot run dry while later sentences render. A final frame with no segment
 * says the reply is complete. Each next segment starts when the current one
 * ends. Mute is purely local and never touches the connection.
 *
 * iOS refuses `play()` on audio that no tap started, and a reply arrives many
 * seconds after the tap that asked for it. So one audio element is unlocked
 * inside the tap (`unlock`, playing a moment of silence) and every segment
 * plays through it.
 */

/** Fixed by the spec for bridge-to-browser audio; TTS headers carry no mime. */
export const TTS_MIME = "audio/ogg";

/** Replies play a quarter faster than Qwen speaks them, pitch unchanged. */
export const VOICE_RATE = 1.25;

/** 50 ms of silent 8 kHz 8-bit mono WAV, as a data URI: something to play inside a tap. */
export const SILENCE_URL = (() => {
  const samples = 400;
  const view = new DataView(new ArrayBuffer(44 + samples));
  const ascii = (offset, text) => [...text].forEach((c, i) => view.setUint8(offset + i, c.charCodeAt(0)));
  ascii(0, "RIFF");
  view.setUint32(4, 36 + samples, true);
  ascii(8, "WAVEfmt ");
  view.setUint32(16, 16, true); // fmt chunk size
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, 8000, true); // sample rate
  view.setUint32(28, 8000, true); // byte rate
  view.setUint16(32, 1, true); // block align
  view.setUint16(34, 8, true); // bits per sample
  ascii(36, "data");
  view.setUint32(40, samples, true);
  for (let i = 0; i < samples; i++) view.setUint8(44 + i, 128); // 8-bit silence is mid-scale
  return `data:audio/wav;base64,${btoa(String.fromCharCode(...new Uint8Array(view.buffer)))}`;
})();

/**
 * Whether this browser lets a page set an audio element's volume. iOS Safari
 * ignores it (volume is the hardware buttons' alone), so there the page can
 * only switch the voice on or off.
 *
 * @param {{volume: number}} audio A spare audio element.
 * @returns {boolean}
 */
export function volumeIsSettable(audio) {
  audio.volume = 0.5;
  return audio.volume === 0.5;
}

/** Collects one turn's chunks and releases whole segments in seq order. */
export class SegmentAssembler {
  constructor() {
    this.chunks = new Map();
    this.nextSeq = 0;
    this.finalSeq = null;
    this.current = [];
    this.ended = false;
  }

  /**
   * Store one chunk.
   *
   * @param {{seq: number, final: boolean, segment?: number, segment_final?: boolean}} header
   * @param {Uint8Array} bytes Chunk payload; empty on the end frame.
   * @returns {"accepted"|"duplicate"|"beyond_final"} What happened to it.
   */
  push(header, bytes) {
    const { seq, final } = header;
    if (seq < this.nextSeq || this.chunks.has(seq)) return "duplicate";
    if (this.finalSeq !== null && (final || seq > this.finalSeq)) return "beyond_final";
    if (final) this.finalSeq = seq;
    this.chunks.set(seq, { bytes, segmentFinal: header.segment_final === true });
    return "accepted";
  }

  /** @returns {Uint8Array[][]} Segments completed since the last call, each as its chunks. */
  takeReady() {
    const ready = [];
    while (this.chunks.has(this.nextSeq)) {
      const { bytes, segmentFinal } = this.chunks.get(this.nextSeq);
      this.chunks.delete(this.nextSeq);
      if (this.nextSeq++ === this.finalSeq) {
        this.ended = true;
        break;
      }
      this.current.push(bytes);
      if (segmentFinal) {
        ready.push(this.current);
        this.current = [];
      }
    }
    return ready;
  }
}

/** Plays one reply per turn, segment by segment, through one reusable, tap-unlocked audio element. */
export class Player {
  /**
   * @param {object} deps
   * @param {(url: string) => HTMLAudioElement} deps.createAudio
   * @param {(blob: Blob) => string} deps.createObjectURL
   * @param {(url: string) => void} deps.revokeObjectURL
   * @param {(level: string, event: string, fields?: object) => void} deps.log
   * @param {() => number} deps.now Milliseconds, for measuring gaps between segments.
   * @param {(error: Error) => void} deps.onError Playback failed, e.g. autoplay
   *     refused. The reply is kept, so `replay` from a tap can still play it.
   * @param {(speaking: boolean) => void} [deps.onSpeaking] A reply started or
   *     stopped being spoken; through any gaps between its segments it stays on.
   * @param {(segment: number) => void} [deps.onSegment] A segment started playing.
   * @param {boolean} [deps.bufferUntilComplete=true] Wait for the complete reply;
   *     false retains immediate playback for controlled comparisons.
   */
  constructor(deps) {
    const { createAudio, createObjectURL, revokeObjectURL, log, now, onError } = deps;
    const { onSpeaking = () => {}, onSegment = () => {}, bufferUntilComplete = true } = deps;
    Object.assign(this, { createAudio, createObjectURL, revokeObjectURL, log, now, onError, onSpeaking, onSegment, bufferUntilComplete });
    this.turn = null;
    this.assembler = null;
    this.segments = [];
    this.next = 0;
    this.waitingSince = null;
    this.audio = null;
    this.url = null;
    this.volume = 100;
    this.speaking = false;
    this.unlocked = false;
    this.playbackInfo = null;
  }

  /**
   * Unlock the audio output. Call synchronously inside a user tap, before any
   * `await`; later replies then play without one. A no-op once a play has
   * succeeded, or while a segment is loaded (playing, or refused and waiting
   * for `replay`).
   */
  unlock() {
    if (this.unlocked || this.url !== null) return;
    this.audio ??= this.createAudio(SILENCE_URL);
    this.audio.src = SILENCE_URL;
    this.audio.play().then(
      () => this.markUnlocked(),
      (error) => this.log("warn", "web.player.unlock.failed", { error: error.name }),
    );
  }

  /**
   * Play the last reply again from its first segment. Call inside a user tap,
   * after `onError`.
   *
   * @returns {boolean} False when there is no reply to play.
   */
  replay() {
    if (this.segments.length === 0 || (this.bufferUntilComplete && !this.assembler?.ended)) return false;
    this.audio?.pause();
    this.release();
    this.next = 0;
    this.playNext();
    return true;
  }

  /** Start collecting audio for `turn`, stopping anything already playing. */
  beginTurn(turn) {
    this.stop();
    this.turn = turn;
    this.assembler = new SegmentAssembler();
  }

  /**
   * Take one decoded `tts.chunk` frame. Default playback begins only after
   * all segments and the contiguous reply-final marker have arrived.
   *
   * @param {{turn: string, seq: number, final: boolean, segment?: number, segment_final?: boolean}} header
   * @param {Uint8Array} payload
   */
  accept(header, payload) {
    if (this.assembler === null || header.turn !== this.turn) {
      this.log("debug", "web.player.chunk.stale", { turn: header.turn, seq: header.seq });
      return;
    }
    const outcome = this.assembler.push(header, payload);
    if (outcome !== "accepted") {
      this.log("warn", "web.player.chunk.rejected", { turn: header.turn, seq: header.seq, outcome });
      return;
    }
    const ready = this.assembler.takeReady();
    if (this.segments.length === 0 && ready.length > 0) {
      const bytes = ready[0].reduce((total, part) => total + part.length, 0);
      this.playbackInfo = { chunks: ready[0].length, bytes };
    }
    this.segments.push(...ready.map((parts) => new Blob(parts, { type: TTS_MIME })));
    if (this.bufferUntilComplete && !this.assembler.ended) return;
    // Start only when the selected buffering policy permits playback.
    const waitingForEnd = this.assembler.ended;
    if (this.url === null && (this.next < this.segments.length || waitingForEnd)) this.playNext();
  }

  /** Set the reply volume, 0-100 (0 mutes), including audio already playing. */
  setVolume(volume) {
    this.volume = volume;
    if (this.audio !== null) this.applyVolume(this.audio);
  }

  applyVolume(audio) {
    audio.muted = this.volume === 0;
    audio.volume = this.volume / 100;
  }

  setSpeaking(speaking) {
    if (this.speaking === speaking) return;
    this.speaking = speaking;
    this.onSpeaking(speaking);
  }

  /** Stop playback and discard the reply, received or partial. Keeps the unlock. */
  stop() {
    this.audio?.pause();
    this.release();
    this.setSpeaking(false);
    this.turn = null;
    this.assembler = null;
    this.segments = [];
    this.next = 0;
    this.waitingSince = null;
    this.playbackInfo = null;
  }

  playNext() {
    const segment = this.next;
    if (segment >= this.segments.length) {
      this.waitOrFinish();
      return;
    }
    if (this.playbackInfo !== null) {
      this.log("info", "web.player.playback.started", { turn: this.turn, ...this.playbackInfo });
      this.playbackInfo = null;
    }
    this.next += 1;
    if (this.waitingSince !== null) {
      this.log("info", "web.player.segment.waited", { turn: this.turn, segment, ms: this.now() - this.waitingSince });
      this.waitingSince = null;
    }
    const url = this.createObjectURL(this.segments[segment]);
    this.url = url;
    if (this.audio === null) this.audio = this.createAudio(url);
    else this.audio.src = url;
    this.audio.onended = () => {
      if (this.url !== url) return;
      this.release();
      this.playNext();
    };
    this.setSpeaking(true);
    this.onSegment(segment);
    this.start(this.audio);
  }

  waitOrFinish() {
    if (this.assembler?.ended) {
      this.waitingSince = null;
      this.setSpeaking(false);
      this.log("info", "web.player.reply.finished", { turn: this.turn, segments: this.segments.length });
      this.releaseAudio();
    } else if (this.turn !== null) {
      this.waitingSince = this.now();
    }
  }

  /**
   * Give the audio element up once a reply has been spoken.
   *
   * An iPhone gives one app one audio session, and the element that played
   * the reply keeps it. The recording that follows then captures one or two
   * chunks and stops, while the microphone track still calls itself live
   * (docs/tech-debt.md; bridge log 2026-11-17/18, 8 failures in the 11
   * recordings that followed a played reply). Clearing the source and
   * dropping the element is what a reconnect used to do, which always worked.
   *
   * The reply itself is kept, so the reply card still plays it: `replay` runs
   * inside a tap and builds a fresh element, which iOS allows.
   */
  releaseAudio() {
    const audio = this.audio;
    if (audio === null) return;
    this.audio = null;
    // The next tap unlocks the new element, as the first tap unlocked this one.
    this.unlocked = false;
    audio.pause();
    audio.removeAttribute("src");
    audio.load();
    this.log("info", "web.player.audio.released", { turn: this.turn });
  }
  start(audio) {
    this.applyVolume(audio);
    // Loading a new src resets playbackRate to defaultPlaybackRate; set both.
    audio.defaultPlaybackRate = VOICE_RATE;
    audio.playbackRate = VOICE_RATE;
    audio.preservesPitch = true;
    const { turn, url } = this;
    audio.play().then(
      () => this.markUnlocked(),
      (error) => {
        if (this.turn !== turn || this.url !== url) return;
        this.log("error", "web.player.playback.failed", { turn: this.turn, error: error.name });
        this.setSpeaking(false);
        this.onError(error);
      },
    );
  }

  markUnlocked() {
    if (this.unlocked) return;
    this.unlocked = true;
    this.log("debug", "web.player.unlock.succeeded");
  }

  release() {
    if (this.url !== null) this.revokeObjectURL(this.url);
    this.url = null;
  }
}
