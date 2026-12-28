/**
 * What this Obsidian can do, for the feasibility test (plan-obsidian-plugin,
 * slice 0): the open questions are the mic and Ogg/Opus playback on mobile.
 * Shown in the panel so a phone's answer can be read off a screenshot.
 */

/** The recorder formats worth knowing about: what the page's mic tries. */
const RECORDER_TYPES = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"] as const;
/** What the bridge sends every reply as. */
const REPLY_TYPE = 'audio/ogg; codecs="opus"';

export interface Probe {
  /** The origin this view runs in, as the bridge sees it in `Origin`. */
  origin: string;
  /** `navigator.mediaDevices.getUserMedia` exists. Not yet a permission. */
  micApi: boolean;
  /** `MediaRecorder` exists. */
  recorder: boolean;
  /**
   * The formats this host *claims* it can record, of `RECORDER_TYPES`.
   *
   * A claim, not a fact. `MediaRecorder.isTypeSupported` over-reports on
   * WebKit: an iPhone answered true for `audio/webm;codecs=opus` on
   * 2026-12-01 and then recorded `audio/mp4; codecs=mp4a.40.2`. The format
   * actually used is in `web.mic.recording.stopped`'s `mime`, which the core
   * reads off the recorder itself.
   */
  recorderTypes: string[];
  /** `canPlayType` for an Ogg/Opus reply: "probably", "maybe" or "". */
  oggOpus: string;
}

/**
 * Probe `win` for the capabilities a voice turn needs.
 *
 * @param win The window the view lives in.
 */
export function probe(win: Window & typeof globalThis): Probe {
  const recorder = typeof win.MediaRecorder === "function";
  return {
    origin: win.location.origin,
    micApi: typeof win.navigator.mediaDevices?.getUserMedia === "function",
    recorder,
    recorderTypes: recorder ? RECORDER_TYPES.filter((type) => win.MediaRecorder.isTypeSupported(type)) : [],
    oggOpus: win.document.createElement("audio").canPlayType(REPLY_TYPE),
  };
}

/** One line per finding, for the panel and for a bug report. */
export function describeProbe(found: Probe): string[] {
  return [
    `Origin: ${found.origin}`,
    `Mic API: ${found.micApi ? "yes" : "no"}`,
    `Recorder claims: ${found.recorder ? found.recorderTypes.join(", ") || "no supported format" : "no"}`,
    `Ogg/Opus playback: ${found.oggOpus || "no"}`,
  ];
}

/**
 * The probe as `web.host.device.probed`'s fields.
 *
 * Short enumerated values, for a log a person reads a month later:
 *
 * - `mime`: the best recorder format this host **claims**, or "none". It is
 *   not proof: see `recorderTypes`. The format a recording really used is in
 *   `web.mic.recording.stopped`. Kept anyway, because what a host claims is
 *   worth comparing between hosts, and because a claim that differs from the
 *   outcome is itself a finding.
 * - `state`: what it says about playing an Ogg/Opus reply ("probably",
 *   "maybe" or "no").
 * - `outcome`: "ok" if a voice turn is possible at all, else "unsupported".
 *
 * The origin is left out on purpose: which host this is belongs in the
 * `hello` frame, once per connection, not on every line.
 *
 * The honest answer would be to build a `MediaRecorder` and read its chosen
 * `mimeType`. That needs a stream, and the only stream available without the
 * microphone comes from an `AudioContext`, which touches the one iOS audio
 * session. Doing that while the panel is being built is the fault of
 * 2026-11-25 (docs/design/design-ios-audio-session.md), so the probe claims
 * and the recording proves.
 *
 * @param found What `probe` saw.
 */
export function probeFields(found: Probe): { mime: string; state: string; outcome: string } {
  const mime = found.recorderTypes[0] ?? "none";
  return {
    mime,
    state: found.oggOpus || "no",
    outcome: found.micApi && found.recorder && mime !== "none" ? "ok" : "unsupported",
  };
}
