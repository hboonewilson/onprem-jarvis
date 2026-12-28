/**
 * The context tray's controls, mixed into `Controller` (`app.js`): asking for
 * the agent's skills, picking them into the tray, and the sidebar
 * (docs/plans/completed/plan-context-tray.md). Each runs with `this` as the controller.
 */

export const CONTEXT_CONTROLS = {
  /** Ask the bridge for the agent's skills: on connecting, and the refresh button. */
  requestSkills() {
    // Not `web.ui.*`: this also runs on connecting, so it is not proof of a
    // tap. `web.ui.*` means the user did it.
    this.log("info", "web.app.skills.requested", {});
    if (this.transport.send("skills.list", {})) this.dispatch({ type: "skills.requested" });
  },

  /** Put a skill in the tray for the next turn, or take it out. */
  toggleSkill(name) {
    this.dispatch({ type: "tray.toggled", name });
    // How many are in the tray now, never which: a skill's name is the agent's.
    this.log("info", "web.ui.skill.toggled", { skills: this.state.tray.length });
  },

  removeSkill(name) {
    this.dispatch({ type: "tray.removed", name });
  },

  clearTray() {
    // The tray's uploads go too, so the files held for them must as well
    // (`attachment_controls.js`): the chip is the only way back to one.
    this.forgetPendingUploads();
    this.dispatch({ type: "tray.cleared" });
  },

  toggleSidebar() {
    this.dispatch({ type: "sidebar.toggled" });
  },

  toggleSidebarSheet() {
    this.dispatch({ type: "sidebar.sheet.toggled" });
  },

  filterContext(query) {
    this.dispatch({ type: "sidebar.query", query });
  },

  /** The tray as it goes with the turn just begun; omitted when empty. */
  turnContext() {
    const { turnSkills: skills, turnFiles: files, turnAttachments: uploads } = this.state;
    if (skills.length === 0 && files.length === 0 && uploads.length === 0) return undefined;
    // The wire carries the bridge's ids; the names are the transcript's.
    const attachments = uploads.map((one) => one.id);
    return {
      ...(skills.length > 0 ? { skills } : {}),
      ...(files.length > 0 ? { files } : {}),
      ...(attachments.length > 0 ? { attachments } : {}),
    };
  },

  /**
   * The bridge is ready: list skills, and catch the Files tab up if it was in use.
   *
   * Only what the backend declares in `hello.ack` is asked for: an echo or a
   * plain chat server would answer `skills.list` with an empty list forever.
   */
  onBridgeReady() {
    if (this.state.capabilities.skills) this.requestSkills();
    if (this.state.files.status !== "idle") this.syncFiles();
  },
};
