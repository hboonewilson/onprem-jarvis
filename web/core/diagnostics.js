/**
 * Browser diagnostics shipped to the bridge log as `client.log`.
 *
 * Phone failures are otherwise invisible: there is no console to read. What
 * ships is warnings, errors, every user action (`web.ui.*`, `web.host.*`, by
 * prefix) and a few milestones, with fields limited to the same short scalars
 * the protocol accepts, so no transcript, reply, file name or error message
 * ever leaves through here. The bridge applies its own allowlist and rate
 * limit too (`onprem_jarvis.bridge.client_log`).
 */

/** Mirrors `ALLOWED_FIELDS` in `onprem_jarvis/bridge/client_log.py`. */
export const SHIPPED_FIELDS = new Set([
  "action", "app_muted", "attachments", "bytes", "chars", "chunks", "code", "disabled", "error", "files", "final",
  "hides", "mime", "mode", "ms", "muted", "open", "outcome", "peak", "rms", "segment", "segments", "seq", "skills",
  "state", "visible", "volume",
]);

/**
 * Event name prefixes shipped without a list entry.
 *
 * `web.ui.*` is every user action, logged once at the controller's public
 * method boundary (`controller.js`); `web.host.*` is what a shell knows about
 * its host and nothing else can. Both are shipped by prefix on purpose: a
 * hand-kept list is how `web.mic.muted` and `web.mic.recording.started`
 * stayed invisible through a debugging session, and a new control cannot
 * forget to add itself to a rule it does not know about.
 */
const SHIPPED_PREFIXES = ["web.ui.", "web.host."];

/**
 * Info and debug events worth seeing on the bridge: one turn's milestones.
 *
 * Only for events outside `SHIPPED_PREFIXES`. Everything here is a thing the
 * code did, not a thing the user did.
 */
const MILESTONES = new Set([
  "web.app.turn.started",
  // Asked for on connecting as well as from the refresh button, so it is
  // not a user action and is not named like one (`context_controls.js`).
  "web.app.skills.requested",
  "web.app.turn.aborted",
  // Cutting Jarvis off: it stops playback mid-reply and so touches the iOS
  // audio session (docs/plans/completed/plan-audio-session-contention.md).
  "web.app.turn.interrupted",
  // A file offered for a turn: its size, never its name (`attachment_controls.js`).
  "web.app.attachment.offered",
  "web.app.recording.stop_tapped",
  // Both ends of the capture window. The start was absent until 2026-11-30,
  // which hid an ordering fault *inside* that window (docs/tech-debt.md).
  "web.mic.recording.started",
  "web.mic.recording.stopped",
  "web.player.unlock.succeeded",
  "web.player.playback.started",
  // Sentence-by-sentence playback: how long the phone waited between segments.
  "web.player.segment.waited",
  "web.player.reply.finished",
  // The audio element given back to iOS after a reply, so the next
  // recording can have the microphone (`player.js`, `releaseAudio`).
  "web.player.audio.released",
  // The mic after the page was backgrounded (docs/tech-debt.md).
  "web.mic.track.checked",
  "web.mic.track.unmuted",
  // The mute toggle. Absent from this set until 2026-11-29, which hid it from
  // the bridge log for a whole debugging session: a track we disable reports
  // `muted: false` while it delivers silence (docs/tech-debt.md).
  "web.mic.muted",
  "web.app.page.hidden",
  "web.app.page.shown",
  "web.app.page.restored",
  "web.app.page.reloading",
]);

const EVENT = /^[a-z][a-z_]*(\.[a-z][a-z_]*){1,3}$/;
const VALUE = /^[A-Za-z0-9_.;=/+: -]{0,64}$/;
/**
 * Fields per event.
 *
 * **This number mirrors the protocol** (`MAX_CLIENT_LOG_FIELDS` in
 * `onprem_jarvis/protocol/payloads.py`) and a test asserts the two are equal.
 * The bridge refuses a frame with more, so truncating here is what keeps a
 * frame valid; raising it here alone would silently lose the fullest frames.
 * **Changing it is a protocol change**: both sides move together and
 * `PROTOCOL_VERSION` is bumped, because a client that truncates to 12 against
 * a bridge that allows 8 loses exactly its most diagnostic events.
 *
 * It went from 8 to 12 in v12. `web.mic.recording.stopped` already sent eight
 * (`chunks, bytes, mime, ms, muted, app_muted, peak, rms`), so the cap, not
 * the usefulness of a field, had become the limit on instrumentation.
 */
const MAX_FIELDS = 12;

const isValue = (v) => typeof v === "boolean" || Number.isSafeInteger(v) || (typeof v === "string" && VALUE.test(v));

/**
 * Decide whether a local log event is shipped, and in what form.
 *
 * Transport events are never shipped: they describe the very socket that would
 * carry them, and a dropped send would log, ship and drop again.
 *
 * Everything else at `info` or `debug` ships if its name starts with one of
 * `SHIPPED_PREFIXES` or is in `MILESTONES`.
 *
 * @param {string} level `debug`, `info`, `warn` or `error`.
 * @param {string} event A `web.`-prefixed event name.
 * @param {object} [fields] The local log fields; `turn` moves to the envelope.
 * @returns {{turn: string|null, payload: object}|null} The frame, or null to keep it local.
 */
export function toClientLog(level, event, fields = {}) {
  if (!event.startsWith("web.") || event.startsWith("web.transport.")) return null;
  const important = level === "warn" || level === "error";
  const byPrefix = SHIPPED_PREFIXES.some((prefix) => event.startsWith(prefix));
  if (!important && !byPrefix && !MILESTONES.has(event)) return null;
  const name = event.slice("web.".length);
  if (!EVENT.test(name)) return null;
  const kept = Object.entries(fields)
    .filter(([key, value]) => SHIPPED_FIELDS.has(key) && isValue(value))
    .slice(0, MAX_FIELDS);
  return {
    turn: typeof fields.turn === "string" ? fields.turn : null,
    payload: { event: name, level: important ? level : "info", fields: Object.fromEntries(kept) },
  };
}

/**
 * Wrap a local log function so shippable events also go to the bridge.
 *
 * @param {(level: string, event: string, fields?: object) => void} local
 * @param {(frame: {turn: string|null, payload: object}) => void} ship
 * @returns {(level: string, event: string, fields?: object) => void}
 */
export function shippingLog(local, ship) {
  return (level, event, fields = {}) => {
    local(level, event, fields);
    const frame = toClientLog(level, event, fields);
    if (frame !== null) ship(frame);
  };
}
