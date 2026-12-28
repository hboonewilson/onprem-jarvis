/**
 * The transcript from the bridge's history, and the past-sessions view
 * (docs/plans/completed/plan-persistent-turns.md, slice 3). Pure handlers,
 * merged into `state.js`.
 */

import { entriesFromTurns } from "./history.js";

const CLOSED = Object.freeze({ open: false, status: "idle", sessions: [], viewing: null });

/** @returns {object} The history fields of the initial state. */
export function initialPast() {
  return {
    // The agent session new turns go to, as the history API last named it.
    currentSession: null,
    // The past-sessions view: open or not, the list ("idle", "loading",
    // "ready", "failed"), and the session being read, if any.
    past: CLOSED,
  };
}

/** Back to the current session's transcript. */
export const closedPast = () => CLOSED;

/**
 * The current session's turns, from the history, become the transcript.
 * Entries the history does not have yet (a turn still running, adopted from
 * `hello.ack`) stay, after it.
 */
function onCurrent(state, { key, turns }) {
  const kept = new Set(turns.map((t) => t.turn));
  const newer = state.entries.filter((e) => !kept.has(e.turn));
  return { ...state, currentSession: key, entries: [...entriesFromTurns(turns), ...newer] };
}

function onViewed(state, { key, turns }) {
  if (state.past.viewing?.key !== key) return state; // another was picked meanwhile
  return { ...state, past: { ...state.past, viewing: { key, status: "ready", entries: entriesFromTurns(turns) } } };
}

const withPast = (state, past) => ({ ...state, past: { ...state.past, ...past } });

/** Local actions on the history and the past-sessions view. */
export const PAST_ACTIONS = {
  "history.current": onCurrent,
  "past.opened": (state) => ({ ...state, past: { ...CLOSED, open: true, status: "loading" } }),
  "past.listed": (state, a) => withPast({ ...state, currentSession: a.current }, { status: "ready", sessions: a.sessions }),
  "past.failed": (state) => withPast(state, { status: "failed" }),
  "past.closed": (state) => ({ ...state, past: CLOSED }),
  "past.viewing": (state, a) => withPast(state, { viewing: { key: a.key, status: "loading", entries: [] } }),
  "past.viewed": onViewed,
  "past.view_failed": (state, a) =>
    state.past.viewing?.key === a.key ? withPast(state, { viewing: { ...state.past.viewing, status: "failed" } }) : state,
};
