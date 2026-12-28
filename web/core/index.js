/**
 * The client core's public API. Shells import from here, not from the files
 * behind it, so those can change without breaking a shell. `README.md` in this
 * folder documents each export.
 */

// Build a client.
export { WS_PATH, bridgeEndpoints, browserPlatform, consoleLog, createClient } from "./client.js";
export { Controller } from "./controller.js";

// What to show: the state, and the phase and main action derived from it.
export { DEFAULT_NAME, initialState } from "./state.js";
export { VOICE_PHASES, mainAction, replayableReply, voicePhase } from "./voice.js";

// Limits and helpers a shell's views need.
export { MAX_TRAY_FILES, MAX_TRAY_SKILLS } from "./context.js";
export { vaultPath } from "./vault.js";
export { MAX_ROWS, treeRows } from "./files.js";
export { MAX_COMPOSER_ROWS, autoGrow, sendKey, touchKeyboard } from "./composer.js";
export { MAX_TRAY_ATTACHMENTS, attachmentProblem } from "./attachments.js";
export { volumeIsSettable } from "./player.js";

// Errors a shell may meet, and the protocol version this core speaks.
export { MicError } from "./mic.js";
export { HistoryUnavailable } from "./history.js";
export { PROTOCOL_VERSION } from "./wire.js";
