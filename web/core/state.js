/**
 * Client state: connection, readiness, the in-flight turn, transcript,
 * playback, and the listener's settings (mic mute, volume, panels).
 *
 * A pure reducer, `reduce(state, action) -> state`, so every transition is
 * testable without a browser. Never mutates its input.
 */

import { ATTACHMENT_ACTIONS, ATTACHMENT_MESSAGES, DEFAULT_ATTACHMENT_BYTES, initialAttachments } from "./attachments.js";
import { CONTEXT_ACTIONS, CONTEXT_MESSAGES, SKILLS_UNAVAILABLE, initialContext, onSkillsUnavailable, withCapabilities, withContext } from "./context.js";
import { FILES_ACTIONS, FILES_MESSAGES, FILES_UNAVAILABLE, initialFiles, onFilesUnavailable } from "./files_state.js";
import { PAST_ACTIONS, closedPast, initialPast } from "./past_state.js";

/** The error shown when the socket drops while a turn is in flight. */
export const CONNECTION_LOST_ERROR = Object.freeze({
  code: "connection_lost",
  message: "Connection lost mid-turn. The agent keeps working; its reply shows here once reconnected.",
  retryable: true,
});

/** The bridge no longer keeps the reply a page asked to play (`reply.replay`). */
export const REPLAY_UNAVAILABLE = "replay_unavailable";

/** Reply volume, 0-100, before the listener changes it. */
export const DEFAULT_VOLUME = 100;

/** What the page calls its assistant until the bridge names it (`BRIDGE_NAME`). */
export const DEFAULT_NAME = "Jarvis";

/** @returns {object} The state before anything has happened. */
export function initialState() {
  return {
    // The bridge's name, which the assistant goes by: from the served page's title.
    name: DEFAULT_NAME,
    connection: "connecting",
    ready: false,
    turn: null,
    phase: "idle",
    label: "",
    recording: false,
    entries: [],
    error: null,
    // The reply text is in; only its audio is still coming. A new turn may start.
    answered: false,
    // The player is speaking a reply. Outlives the turn: audio plays on after it ends.
    speaking: false,
    micMuted: false,
    volume: DEFAULT_VOLUME,
    // "toggle" where the device ignores a page's volume (iOS Safari): on or off only.
    volumeControl: "slider",
    transcriptHidden: false,
    sheetOpen: false,
    // Each spoken segment's text, for captions; kept until the next turn starts.
    captions: { turn: null, texts: [] },
    playingSegment: null,
    // The latest reply with audio the bridge keeps, for the reply card: {turn} or null.
    lastReply: null,
    // The last turn whose reply this page played; kept across reloads (saved.js).
    heardTurn: null,
    // The host app is in the background: what plays now is not heard.
    hostHidden: false,
    // The Obsidian vault's folder on the agent's machine, from this connection's hello.ack (vault.js).
    vaultRoot: null,
    ...initialContext(),
    ...initialAttachments(),
    ...initialFiles(),
    ...initialPast(),
  };
}

function settleEntries(entries, turn) {
  const settles = (e) => e.pending && e.turn === turn;
  return entries.map((e) => (settles(e) ? { ...e, pending: false, interrupted: true } : e));
}

function endTurn(state, extra = {}) {
  return {
    ...state,
    turn: null,
    phase: "idle",
    label: "",
    recording: false,
    answered: false,
    entries: settleEntries(state.entries, state.turn),
    ...extra,
  };
}

function upsertEntry(entries, turn, role, update) {
  const index = entries.findIndex((e) => e.turn === turn && e.role === role);
  const base = index === -1 ? { id: `${turn}:${role}`, turn, role, text: "", pending: false, interrupted: false } : entries[index];
  const next = { ...base, ...update(base) };
  return index === -1 ? [...entries, next] : entries.with(index, next);
}

function onConnection(state, status) {
  const open = status === "open";
  const next = { ...state, connection: status, ready: open ? state.ready : false, vaultRoot: open ? state.vaultRoot : null };
  if (status === "open" || state.turn === null) return next;
  return endTurn(next, { error: CONNECTION_LOST_ERROR });
}

function onStatus(state, message) {
  const { phase, label } = message.payload;
  if (phase === "idle" && state.turn !== null && message.turn === state.turn) return endTurn(state);
  return { ...state, phase, label };
}

/**
 * Catch up on the bridge's latest turn, from `hello.ack`. The turn ran on
 * while this page was away (docs/plans/completed/plan-persistent-turns.md): show
 * what was said and replied, and follow it if it is still running. Its audio
 * is not played; a turn this page did not start never reaches the player.
 */
function adoptTurn(state, record) {
  if (record === undefined) return state;
  const { turn, phase, label, heard, reply, answered = false, context = {} } = record;
  let entries = state.entries;
  if (heard !== undefined) {
    const chips = withContext(context.skills ?? [], context.files ?? [], namesOf(record.attachments ?? []));
    entries = upsertEntry(entries, turn, "user", () => ({ text: heard, skills: undefined, files: undefined, attachments: undefined, ...chips, pending: false, interrupted: false }));
  }
  const running = phase !== "idle";
  const lastReply = !running && answered && (record.spoken ?? 0) > 0 ? { turn } : state.lastReply;
  if (reply !== undefined) {
    entries = upsertEntry(entries, turn, "agent", () => ({ text: reply, pending: running && !answered, interrupted: !running && !answered }));
  }
  // Only a page that lost this turn mid-way is told how it ended; a fresh page just shows it.
  const lost = state.error?.code === CONNECTION_LOST_ERROR.code;
  const error = lost ? (record.error ?? null) : state.error;
  if (!running) return { ...state, entries, error, lastReply };
  return { ...state, entries, error, lastReply, turn, phase, label, answered, recording: false };
}

const SERVER_HANDLERS = {
  // A later ack on the same connection only says the bridge is ready again; it names
  // no vault and no capabilities, and neither is forgotten over a reconnect to the
  // same bridge: a tab that blinked back would be worse than one shown a beat late.
  "hello.ack": (state, m) =>
    adoptTurn(
      {
        ...state,
        ready: m.payload.ready,
        vaultRoot: m.payload.vault_root ?? state.vaultRoot,
        attachmentLimit: m.payload.max_attachment_bytes ?? state.attachmentLimit,
        ...withCapabilities(state, m.payload.capabilities),
      },
      m.payload.turn,
    ),
  status: onStatus,
  transcript: (state, m) => ({
    ...state,
    entries: upsertEntry(state.entries, m.turn, "user", () => ({ text: m.payload.text, ...withContext(state.turnSkills, state.turnFiles, namesOf(state.turnAttachments)) })),
  }),
  "reply.delta": (state, m) => ({
    ...state,
    entries: upsertEntry(state.entries, m.turn, "agent", (e) => ({ text: e.text + m.payload.text, pending: true })),
  }),
  "reply.final": (state, m) => ({
    ...state,
    answered: true,
    entries: upsertEntry(state.entries, m.turn, "agent", () => ({ text: m.payload.text, pending: false })),
  }),
  "reply.segment": (state, m) => {
    const texts = state.captions.turn === m.turn ? [...state.captions.texts] : [];
    texts[m.payload.segment] = m.payload.text;
    return { ...state, captions: { turn: m.turn, texts }, lastReply: { turn: m.turn } };
  },
  error: (state, m) => {
    if (m.payload.code === SKILLS_UNAVAILABLE) return onSkillsUnavailable(state);
    if (m.payload.code === FILES_UNAVAILABLE) return onFilesUnavailable(state);
    if (m.payload.code === REPLAY_UNAVAILABLE) return { ...state, error: m.payload, lastReply: null };
    return state.turn === null ? { ...state, error: m.payload } : endTurn(state, { error: m.payload });
  },
  ...CONTEXT_MESSAGES,
  ...ATTACHMENT_MESSAGES,
  ...FILES_MESSAGES,
};

// A replayed reply's captions and errors are for the reply card's turn, not the current one.
const isReplay = (state, message) =>
  (message.type === "reply.segment" || message.type === "error") && message.turn === state.lastReply?.turn;

function onServer(state, message) {
  // Frames for a turn we already left (aborted, superseded, dropped) are noise.
  if (message.turn !== null && message.turn !== state.turn && !isReplay(state, message)) return state;
  return SERVER_HANDLERS[message.type](state, message);
}

/** The names of `{id, name}` uploads, for a transcript chip. */
const namesOf = (uploads) => uploads.map((one) => one.name);

function onTurnStarted(state, { turn, mode, text, skills = [], files = [], attachments = [] }) {
  const voice = mode === "voice";
  // The tray is cleared below, so the names are taken from it first: the
  // turn itself carries only the bridge's ids.
  const uploads = attachments.map((id) => ({ id, name: state.attachments.find((one) => one.id === id)?.name ?? id }));
  const entries = voice ? state.entries : upsertEntry(state.entries, turn, "user", () => ({ text, ...withContext(skills, files, namesOf(uploads)) }));
  return {
    ...state,
    captions: { turn: null, texts: [] },
    turn,
    phase: voice ? "receiving_audio" : "agent_running",
    label: "",
    recording: voice,
    answered: false,
    entries,
    error: null,
    tray: [],
    trayFiles: [],
    // An upload that is still going, or was refused, cannot go with a turn,
    // and the tray empties either way: a chip left behind would be sent twice.
    attachments: [],
    lastReply: null,
    // A new turn goes to the current session: stop reading a past one.
    past: closedPast(),
    turnSkills: skills,
    turnFiles: files,
    turnAttachments: uploads,
  };
}

function clampVolume(volume, previous) {
  return Number.isFinite(volume) ? Math.min(100, Math.max(0, Math.round(volume))) : previous;
}

const ACTION_HANDLERS = {
  "connection.changed": (state, a) => onConnection(state, a.status),
  "server.message": (state, a) => onServer(state, a.message),
  "turn.started": onTurnStarted,
  "recording.finished": (state) => ({ ...state, recording: false }),
  "turn.aborted": (state) => endTurn(state),
  "page.named": (state, a) => ({ ...state, name: a.name.trim() || DEFAULT_NAME }),
  "mic.mute.toggled": (state) => ({ ...state, micMuted: !state.micMuted }),
  "playback.changed": (state, a) => ({
    ...state,
    speaking: a.speaking,
    playingSegment: a.speaking ? state.playingSegment : null,
    heardTurn: a.speaking && a.turn && !state.hostHidden ? a.turn : state.heardTurn,
  }),
  // Leaving mid-reply means the reply was not heard; the reply card offers it again.
  "host.visibility": (state, a) => ({
    ...state,
    hostHidden: !a.visible,
    heardTurn: !a.visible && state.speaking ? null : state.heardTurn,
  }),
  "playback.segment": (state, a) => ({ ...state, playingSegment: a.segment }),
  "volume.changed": (state, a) => ({ ...state, volume: clampVolume(a.volume, state.volume) }),
  "volume.control": (state, a) => ({ ...state, volumeControl: a.control }),
  "transcript.toggled": (state) => ({ ...state, transcriptHidden: !state.transcriptHidden }),
  "sheet.toggled": (state) => ({ ...state, sheetOpen: !state.sheetOpen }),
  // A fresh agent conversation: nothing of the old one stays on screen.
  // The bridge deletes that conversation's uploads, so a chip for one is a lie.
  "session.ended": (state) => ({ ...endTurn(state), entries: [], error: null, speaking: false, tray: [], trayFiles: [], attachments: [], lastReply: null, heardTurn: null }),
  // The listener's settings, kept across a reload; the transcript comes from the bridge.
  "saved.restored": (state, a) => ({
    ...state,
    volume: clampVolume(a.volume, state.volume),
    micMuted: a.micMuted === true,
    heardTurn: typeof a.heardTurn === "string" ? a.heardTurn : state.heardTurn,
  }),
  "error.raised": (state, a) => ({ ...state, error: a.error }),
  "error.cleared": (state) => ({ ...state, error: null }),
  ...CONTEXT_ACTIONS,
  ...ATTACHMENT_ACTIONS,
  ...FILES_ACTIONS,
  ...PAST_ACTIONS,
};

/**
 * Apply one action.
 *
 * @param {object} state Current state; not modified.
 * @param {{type: string}} action See ACTION_HANDLERS for the vocabulary.
 * @returns {object} The next state, or the same object if nothing changed.
 * @throws {Error} For an unknown action type: a typo, not a runtime condition.
 */
export function reduce(state, action) {
  const handler = ACTION_HANDLERS[action.type];
  if (handler === undefined) throw new Error(`Unknown state action '${action.type}'.`);
  return handler(state, action);
}
