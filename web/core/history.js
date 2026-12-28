/**
 * The bridge's history API: past sessions and their turns, and how a turn
 * becomes transcript entries (docs/plans/completed/plan-persistent-turns.md,
 * slice 3). Mirrors `onprem_jarvis.bridge.history_api`.
 *
 * The transcript lives on the bridge, so it outlives the tab and reads the
 * same on every device. Answers are checked before use: a wrong shape is
 * `HistoryUnavailable`, never a half-drawn transcript.
 */

import { withContext } from "./context.js";

const isString = (v) => typeof v === "string";
const isObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const isCount = (v) => Number.isInteger(v) && v >= 0;
const isStringList = (v) => v === undefined || (Array.isArray(v) && v.every(isString));

const isSession = (s) =>
  isObject(s) && isString(s.key) && isString(s.started_at) && isString(s.last_at) && isCount(s.turns) && isString(s.title);
const isTurn = (t) =>
  isObject(t) &&
  isString(t.turn) &&
  isString(t.at) &&
  isString(t.heard) &&
  isObject(t.context) &&
  isStringList(t.context.skills) &&
  isStringList(t.context.files) &&
  (t.reply === null || isString(t.reply)) &&
  isString(t.outcome);
const isSessionsAnswer = (a) => isObject(a) && isString(a.current) && Array.isArray(a.sessions) && a.sessions.every(isSession);
const isTurnsAnswer = (a) => isObject(a) && isString(a.key) && Array.isArray(a.turns) && a.turns.every(isTurn);

/** The history could not be read: the bridge keeps none, refused, or answered oddly. */
export class HistoryUnavailable extends Error {
  name = "HistoryUnavailable";
}

/** Reads the bridge's history API. */
export class HistoryClient {
  /**
   * @param {object} deps
   * @param {(path: string, init: object) => Promise<{ok: boolean, status: number, json: () => Promise<unknown>}>} deps.fetch
   * @param {(level: string, event: string, fields?: object) => void} deps.log
   */
  constructor({ fetch, log }) {
    Object.assign(this, { fetch, log });
  }

  /** @returns {Promise<{current: string, sessions: object[]}>} Every session kept, newest first. */
  sessions() {
    return this.get("/api/sessions", isSessionsAnswer);
  }

  /** @returns {Promise<{key: string, turns: object[]}>} One session's turns, in order. */
  turns(key) {
    return this.get(`/api/sessions/${encodeURIComponent(key)}/turns`, isTurnsAnswer);
  }

  async get(path, valid) {
    const response = await this.fetch(path, { cache: "no-store", credentials: "same-origin" });
    if (!response.ok) throw new HistoryUnavailable(`The bridge answered ${response.status} for ${path}.`);
    const body = await response.json();
    if (!valid(body)) throw new HistoryUnavailable(`The bridge's answer for ${path} was not the expected shape.`);
    return body;
  }
}

/**
 * A session's turns as transcript entries: the words, then the reply. A reply
 * that did not finish shows as interrupted.
 *
 * @param {object[]} turns From `HistoryClient.turns`.
 * @returns {object[]} Entries as `state.js` keeps them.
 */
export function entriesFromTurns(turns) {
  return turns.flatMap(({ turn, heard, context, reply, outcome, attachments = [] }) => {
    // The uploads are named, not identified: the ids in `context.attachments`
    // point at files the bridge deleted when the session ended.
    const chips = withContext(context.skills ?? [], context.files ?? [], attachments.map((one) => one.name));
    const user = { id: `${turn}:user`, turn, role: "user", text: heard, ...chips, pending: false, interrupted: false };
    if (reply === null) return [user];
    const agent = { id: `${turn}:agent`, turn, role: "agent", text: reply, pending: false, interrupted: outcome !== "answered" };
    return [user, agent];
  });
}
