/**
 * Where the conversation stands, and what the one main control does now.
 *
 * Every client shows the same states and offers the same main action; only the
 * words and the drawing differ. So the decision lives here, and each shell maps
 * a `voicePhase` onto its own labels (the web page: `views.js`).
 */

/**
 * The phases, in the order they are checked. `ready` is the resting state.
 *
 * - `offline`: no open connection to the bridge.
 * - `starting`: connected, but the bridge is not ready yet.
 * - `listening`: recording the user.
 * - `reply_blocked`: the device refused to play the reply until a tap.
 * - `speaking`: playing the reply.
 * - `preparing`: the reply text is in; its voice is still being made.
 * - `thinking`: a turn is in flight and unanswered.
 * - `muted`: idle, with the mic muted.
 * - `missed`: idle, with a reply this client never played.
 * - `ready`: idle.
 */
export const VOICE_PHASES = Object.freeze([
  "offline",
  "starting",
  "listening",
  "reply_blocked",
  "speaking",
  "preparing",
  "thinking",
  "muted",
  "missed",
  "ready",
]);

/** What the main control does in each phase, and whether it is usable. */
const MAIN_ACTIONS = Object.freeze({
  offline: { action: "talk", disabled: true },
  starting: { action: "talk", disabled: true },
  listening: { action: "send", disabled: false },
  reply_blocked: { action: "replay", disabled: false },
  speaking: { action: "interrupt", disabled: false },
  preparing: { action: "interrupt", disabled: false },
  thinking: { action: "interrupt", disabled: false },
  muted: { action: "talk", disabled: true },
  missed: { action: "talk", disabled: false },
  ready: { action: "talk", disabled: false },
});

/**
 * The latest reply, if it can be played again now: idle, connected, and not
 * already waiting on a tap. `missed` when this client never played it.
 *
 * @param {object} state From `state.js`.
 * @returns {{turn: string, missed: boolean}|null}
 */
export function replayableReply(state) {
  const { lastReply } = state;
  const idle = state.turn === null && !state.speaking && !state.recording;
  const usable = state.connection === "open" && state.ready && state.error?.code !== "playback_blocked";
  if (lastReply === null || !idle || !usable) return null;
  return { turn: lastReply.turn, missed: lastReply.turn !== state.heardTurn };
}

/**
 * @param {object} state From `state.js`.
 * @returns {string} One of `VOICE_PHASES`.
 */
export function voicePhase(state) {
  if (state.connection !== "open") return "offline";
  if (!state.ready) return "starting";
  if (state.recording) return "listening";
  if (state.error?.code === "playback_blocked") return "reply_blocked";
  if (state.speaking) return "speaking";
  if (state.turn !== null) return state.answered ? "preparing" : "thinking";
  if (state.micMuted) return "muted";
  if (replayableReply(state)?.missed) return "missed";
  return "ready";
}

/**
 * The main control: talk, send, interrupt or play reply.
 *
 * @param {object} state From `state.js`.
 * @returns {{action: "talk"|"send"|"interrupt"|"replay", disabled: boolean}}
 */
export function mainAction(state) {
  return { ...MAIN_ACTIONS[voicePhase(state)] };
}
