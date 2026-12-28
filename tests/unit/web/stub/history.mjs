// The stub bridge's turn history, in memory: the two `/api/` routes the page
// reads (`onprem_jarvis.bridge.history_api`), and `session.new` starting a fresh
// session. Shared by every socket, so a reconnected page finds its transcript.

const SESSIONS = "/api/sessions";
const TURNS = /^\/api\/sessions\/([^/]+)\/turns$/;

export class StubHistory {
  /** @param {{now?: () => string}} options `now`: an ISO timestamp, injectable for tests. */
  constructor({ now = () => new Date().toISOString() } = {}) {
    this.now = now;
    this.sessions = [];
    this.count = 0;
    this.newSession();
  }

  get current() {
    return this.sessions.at(-1);
  }

  /** Move new turns to a fresh session, as the bridge's `session.new` does. */
  newSession() {
    const at = this.now();
    this.count += 1;
    this.sessions.push({ key: `stub-${this.count}`, started_at: at, last_at: at, turns: [] });
  }

  /** Keep a finished turn in the current session. */
  record({ turn, heard, reply, skills = [], files = [], attachments = [] }) {
    const at = this.now();
    const context = {
      ...(skills.length > 0 ? { skills } : {}),
      ...(files.length > 0 ? { files } : {}),
      ...(attachments.length > 0 ? { attachments: attachments.map((one) => one.id) } : {}),
    };
    // The bridge keeps the names beside the ids: the files themselves are
    // gone once the session ends (`HistoryTurn.attachments`).
    this.current.turns.push({ turn, at, heard, context, reply, outcome: "answered", attachments });
    this.current.last_at = at;
  }

  /**
   * @param {string} path The request's path, decoded.
   * @returns {{status: number, body: object} | null} The answer, or null for a path that is not `/api/`.
   */
  answer(path) {
    if (path === SESSIONS) {
      // As the bridge, which saves a session with its first turn.
      const kept = this.sessions.filter((s) => s.turns.length > 0);
      const sessions = kept.toReversed().map(({ key, started_at, last_at, turns }) => ({
        key,
        started_at,
        last_at,
        turns: turns.length,
        title: turns[0]?.heard ?? "",
      }));
      return { status: 200, body: { current: this.current.key, sessions } };
    }
    const key = TURNS.exec(path)?.[1];
    if (key === undefined) return path.startsWith("/api/") ? { status: 404, body: { error: `No API route ${path}.` } } : null;
    const session = this.sessions.find((s) => s.key === key);
    if (session === undefined) return { status: 404, body: { error: `No session ${key}.` } };
    return { status: 200, body: { key, turns: session.turns } };
  }
}
