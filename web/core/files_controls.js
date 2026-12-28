/**
 * The Files tab's controls, mixed into `Controller` (`app.js`): syncing a
 * root's tree, checking each delta before it changes the tree, and picking
 * files for the next turn (docs/plans/completed/plan-context-tray.md, "Sync").
 * Each runs with `this` as the controller.
 */

import { applyPatch, treeHash } from "./files.js";

export const FILES_CONTROLS = {
  /**
   * Ask for a root's tree. Holding a version of that root from this bridge
   * run, only the missed deltas come back; otherwise a snapshot.
   */
  syncFiles(root = this.state.files.root, { fresh = false } = {}) {
    const files = this.state.files;
    const held = !fresh && root === files.root && files.epoch !== null;
    const payload = { root: root ?? undefined, epoch: held ? files.epoch : undefined, version: held ? files.version : undefined };
    if (this.transport.send("files.sync", payload)) this.dispatch({ type: "files.requested" });
  },

  /** Show another root: always a fresh snapshot. */
  pickRoot(root) {
    if (root !== this.state.files.root) this.syncFiles(root, { fresh: true });
  },

  /**
   * Switch the sidebar's tab; the Files tab syncs on first use.
   *
   * A tab the backend does not declare is refused by the reducer, so nothing
   * is synced for it either (`availableTab` in `context.js`).
   */
  showTab(tab) {
    this.dispatch({ type: "sidebar.tab", tab });
    if (this.state.tab === "files" && this.state.files.status === "idle") this.syncFiles();
  },

  toggleFolder(path) {
    this.dispatch({ type: "files.folder.toggled", path });
  },

  /** Put a file (absolute path) in the tray for the next turn, or take it out. */
  toggleFile(path) {
    this.dispatch({ type: "tray.file.toggled", path });
    // How many notes are in the tray now, never their paths.
    this.log("info", "web.ui.note.toggled", { files: this.state.trayFiles.length });
  },

  removeFile(path) {
    this.dispatch({ type: "tray.file.removed", path });
  },

  /** Deltas are checked one at a time, in arrival order. */
  onFilesDelta(delta) {
    this.filesQueue = (this.filesQueue ?? Promise.resolve()).then(() => this.applyFilesDelta(delta));
    return this.filesQueue;
  },

  /** Apply a delta only onto the version it starts from, and only if the hash then matches. */
  async applyFilesDelta(delta) {
    const files = this.state.files;
    if (delta.root !== files.root || delta.epoch !== files.epoch || delta.base < files.version) return;
    if (delta.base > files.version) return this.resyncFiles("gap");
    let entries;
    try {
      entries = applyPatch(files.entries, delta.patch);
    } catch {
      return this.resyncFiles("unfit");
    }
    if ((await treeHash(entries)) !== delta.hash) return this.resyncFiles("mismatch");
    this.dispatch({ type: "files.delta.applied", version: delta.version, hash: delta.hash, entries });
  },

  /** The tree can no longer be trusted: start again from a snapshot. */
  resyncFiles(outcome) {
    this.log("warn", "web.files.resync", { outcome });
    this.syncFiles(this.state.files.root, { fresh: true });
  },
};
