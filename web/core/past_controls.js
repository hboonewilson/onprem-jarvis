/**
 * The history's controls, mixed into `Controller` (`app.js`): the current
 * session's transcript from the bridge, and reading past sessions
 * (docs/plans/completed/plan-persistent-turns.md, slice 3). Each runs with
 * `this` as the controller. A history that cannot be read is logged and
 * shown as such; voice turns never wait on it.
 */

export const PAST_CONTROLS = {
  /** Load the current session's transcript. Kept as `historyLoading` for tests. */
  loadCurrentHistory() {
    this.historyLoading = (async () => {
      try {
        const { current } = await this.history.sessions();
        const { turns } = await this.history.turns(current);
        this.dispatch({ type: "history.current", key: current, turns });
      } catch (error) {
        this.log("warn", "web.app.history.failed", { error: error.name });
      }
    })();
    return this.historyLoading;
  },

  /** The transcript header's button: open the list, go back to it, or close it. */
  async togglePast() {
    const { open, viewing } = this.state.past;
    this.log("info", "web.ui.past.toggled", { open: viewing !== null || !open });
    if (viewing !== null) return this.listPast();
    if (open) return this.dispatch({ type: "past.closed" });
    return this.listPast();
  },

  async listPast() {
    this.dispatch({ type: "past.opened" });
    try {
      const { current, sessions } = await this.history.sessions();
      this.dispatch({ type: "past.listed", current, sessions });
    } catch (error) {
      this.log("warn", "web.app.past.failed", { error: error.name });
      this.dispatch({ type: "past.failed" });
    }
  },

  /** Read one past session; the current one is just the transcript again. */
  async viewSession(key) {
    // No session key: it names the agent and the day the user talked to it.
    this.log("info", "web.ui.past.session.viewed", {});
    if (key === this.state.currentSession) return this.dispatch({ type: "past.closed" });
    this.dispatch({ type: "past.viewing", key });
    try {
      const { turns } = await this.history.turns(key);
      this.dispatch({ type: "past.viewed", key, turns });
    } catch (error) {
      this.log("warn", "web.app.past.session.failed", { error: error.name });
      this.dispatch({ type: "past.view_failed", key });
    }
  },
};
