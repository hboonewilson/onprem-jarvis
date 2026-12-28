/**
 * The Files tab's state: which root, the tree as last synced (epoch, version,
 * hash, entries), and which folders are open
 * (docs/plans/completed/plan-context-tray.md). Pure handlers, merged into `state.js`.
 *
 * Deltas are checked (hash) by the controller before `files.delta.applied`;
 * the reducer only records what was checked.
 */

export const FILES_UNAVAILABLE = "files_unavailable";

/** @returns {object} The Files fields of the initial state. */
export function initialFiles() {
  return {
    // "idle" until first asked; then "loading", "ready" or "failed".
    files: { status: "idle", root: null, roots: [], epoch: null, version: null, hash: null, entries: {} },
    // Folders the user opened, by path relative to the root.
    open: {},
  };
}

function onSnapshot(state, { payload }) {
  const sameRoot = payload.root === state.files.root;
  return {
    ...state,
    files: {
      status: "ready",
      root: payload.root,
      roots: payload.roots,
      epoch: payload.epoch,
      version: payload.version,
      hash: payload.hash,
      entries: payload.entries,
    },
    open: sameRoot ? state.open : {},
  };
}

/** Local actions on the Files tab. */
export const FILES_ACTIONS = {
  "files.requested": (state) => ({ ...state, files: { ...state.files, status: "loading" } }),
  "files.delta.applied": (state, a) => ({
    ...state,
    files: { ...state.files, version: a.version, hash: a.hash, entries: a.entries },
  }),
  "files.folder.toggled": (state, a) => ({ ...state, open: { ...state.open, [a.path]: !state.open[a.path] } }),
};

/** Server messages about the Files tab; deltas go through the controller first. */
export const FILES_MESSAGES = {
  "files.snapshot": onSnapshot,
  "files.delta": (state) => state,
};

export function onFilesUnavailable(state) {
  return { ...state, files: { ...state.files, status: "failed" } };
}
