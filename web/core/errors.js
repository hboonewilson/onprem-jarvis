/**
 * The errors the controller raises itself, as `state.error` carries them:
 * `{code, message, retryable}`. The bridge's own errors arrive as frames.
 */

export const SEND_FAILED = {
  code: "send_failed",
  message: "Could not reach the bridge to start the turn. Wait for Ready and try again.",
  retryable: true,
};
export const MIC_STALLED = {
  code: "mic_stalled",
  message: "The microphone stopped recording, which happens after the app was in the background. Reload the page and tap again.",
  retryable: true,
};
/**
 * The host has delivered nothing several times running, so "try again" is
 * no longer honest advice. Obsidian's iOS webview did this for an afternoon
 * while Safari on the same phone recorded normally, and no reload, restart or
 * reinstall changed it (docs/tech-debt.md, 2026-11-29). A shell that knows
 * where else its listener can go should say so (`clients/obsidian`).
 */
export const MIC_DEAD = {
  code: "mic_dead",
  message: "The microphone has delivered no sound several times running, so this app cannot record here. Try Jarvis in a browser instead.",
  retryable: false,
};
/**
 * The bridge speaks a protocol version this bundle does not. Nothing either
 * side sends can be understood, so retrying is pointless.
 *
 * The page reloads itself and is served the matching bundle (`web/main.js`,
 * `StaleReload`). A plug-in cannot reload its host, and its copy of this
 * bundle is whatever the listener installed, so it has to be updated. Each
 * shell says how in its own words (`clients/obsidian`).
 */
export const VERSION_STALE = {
  code: "version_stale",
  message: "This client is older than the bridge it is talking to. Update it to carry on.",
  retryable: false,
};
export const PLAYBACK_BLOCKED = {
  code: "playback_blocked",
  message: "The browser held back the spoken reply. Tap Play reply to hear it.",
  retryable: true,
};
/**
 * A file the client will not offer. The message says which file and why, so
 * it is filled in per file (`attachments.js`, `attachmentProblem`).
 */
export const ATTACHMENT_FAILED = { code: "attachment_failed", message: "", retryable: false };
export const playbackFailed = (name) => ({
  code: "playback_failed",
  message: `The spoken reply could not play (${name}). The text is above.`,
  retryable: false,
});
