/**
 * The context tray's state: the agent's skills, the tray of skills picked for
 * the next turn, and the sidebar that lists them
 * (docs/plans/completed/plan-context-tray.md). Pure handlers, merged into the reducer
 * in `state.js`.
 */

/** OpenClaw resolves at most eight skill references in one message. */
export const MAX_TRAY_SKILLS = 8;
/** Files one turn may carry (`onprem_jarvis.protocol.MAX_TURN_FILES`). */
export const MAX_TRAY_FILES = 20;

/**
 * What a client assumes the backend can do until `hello.ack` says otherwise.
 *
 * Skills and files, so a bridge too old to declare anything behaves exactly
 * as before. Not attachments: nothing older than v11 has a store, and a v11
 * bridge always declares them, so assuming them could only offer a paperclip
 * that does not work.
 */
export const DEFAULT_CAPABILITIES = Object.freeze({ skills: true, files: true, attachments: false });

/**
 * The sidebar tab to show, given what the backend declares.
 *
 * A tab for something the backend cannot do could never hold anything, so the
 * sidebar falls back to whichever one is declared.
 *
 * @param {"skills"|"files"} tab The tab asked for.
 * @param {{skills: boolean, files: boolean}} capabilities From `state.capabilities`.
 * @returns {"skills"|"files"} The tab to show; `tab` unchanged when neither is declared,
 *   because then the whole sidebar is hidden and the value never reaches the eye.
 */
export function availableTab(tab, capabilities) {
  if (capabilities[tab]) return tab;
  if (capabilities.skills) return "skills";
  if (capabilities.files) return "files";
  return tab;
}

/** @returns {object} The context fields of the initial state. */
export function initialContext() {
  return {
    // What the backend declares it can do, from `hello.ack` (plan-open-source.md, slice 4).
    capabilities: { ...DEFAULT_CAPABILITIES },
    // "idle" until first asked; then "loading", "ready" or "failed".
    skills: { status: "idle", items: [] },
    // Skill names picked for the next turn, in the order picked.
    tray: [],
    // Absolute paths picked from the Files tab for the next turn.
    trayFiles: [],
    // The tray as it went with the current turn, for the user's transcript entry.
    turnSkills: [],
    turnFiles: [],
    // Which sidebar tab shows: "skills" or "files".
    tab: "skills",
    sidebarHidden: false,
    // Phones: the sidebar is a sheet over the stage.
    sidebarOpen: false,
    query: "",
  };
}

function toggleTray(state, name) {
  if (state.tray.includes(name)) return { ...state, tray: state.tray.filter((n) => n !== name) };
  if (state.tray.length >= MAX_TRAY_SKILLS) return state;
  return { ...state, tray: [...state.tray, name] };
}

function toggleFile(state, path) {
  if (state.trayFiles.includes(path)) return { ...state, trayFiles: state.trayFiles.filter((p) => p !== path) };
  if (state.trayFiles.length >= MAX_TRAY_FILES) return state;
  return { ...state, trayFiles: [...state.trayFiles, path] };
}

function onSkills(state, message) {
  const listed = new Set(message.payload.skills.map((s) => s.name));
  return {
    ...state,
    skills: { status: "ready", items: message.payload.skills },
    tray: state.tray.filter((name) => listed.has(name)),
  };
}

/** Local actions: picking skills and using the sidebar. */
export const CONTEXT_ACTIONS = {
  "skills.requested": (state) => ({ ...state, skills: { ...state.skills, status: "loading" } }),
  "tray.toggled": (state, a) => toggleTray(state, a.name),
  "tray.removed": (state, a) => ({ ...state, tray: state.tray.filter((n) => n !== a.name) }),
  "tray.file.toggled": (state, a) => toggleFile(state, a.path),
  "tray.file.removed": (state, a) => ({ ...state, trayFiles: state.trayFiles.filter((p) => p !== a.path) }),
  // Clear takes the uploads too: the chip is the only way back to one.
  "tray.cleared": (state) => ({ ...state, tray: [], trayFiles: [], attachments: [] }),
  // A turn that could not be sent keeps what was picked for it.
  "tray.restored": (state, a) => ({ ...state, tray: a.skills, trayFiles: a.files }),
  "sidebar.tab": (state, a) => ({ ...state, tab: availableTab(a.tab, state.capabilities) }),
  "sidebar.toggled": (state) => ({ ...state, sidebarHidden: !state.sidebarHidden }),
  "sidebar.sheet.toggled": (state) => ({ ...state, sidebarOpen: !state.sidebarOpen }),
  "sidebar.query": (state, a) => ({ ...state, query: a.query }),
};

/**
 * What `hello.ack` says the backend can do, and the tab that leaves showing.
 *
 * An ack that names no capabilities (an older bridge, or the readiness
 * recheck's second ack) leaves what the client already holds.
 *
 * @param {object} state Current state.
 * @param {{skills: boolean, files: boolean}|undefined} declared From the ack's payload.
 * @returns {object} The capabilities and tab fields to merge into the state.
 */
export function withCapabilities(state, declared) {
  const capabilities = declared ?? state.capabilities;
  return { capabilities, tab: availableTab(state.tab, capabilities) };
}

/** Server messages about the context tray. */
export const CONTEXT_MESSAGES = { skills: onSkills };

/** The bridge could not list skills: the sidebar says so, the voice state is untouched. */
export const SKILLS_UNAVAILABLE = "skills_unavailable";

export function onSkillsUnavailable(state) {
  return { ...state, skills: { ...state.skills, status: "failed" } };
}

/**
 * The fields a user entry gains from what its turn carried.
 *
 * The tray empties as the turn begins, so the entry is the only thing left
 * that says what went with it. Attachments are named, not identified: the
 * wire carries bridge-issued ids, which mean nothing to a reader.
 *
 * @param {readonly string[]} skills Skill names.
 * @param {readonly string[]} files Absolute paths.
 * @param {readonly string[]} attachments Upload names.
 * @returns {object} Only the fields that have something in them.
 */
export function withContext(skills, files, attachments = []) {
  return {
    ...(skills.length > 0 ? { skills } : {}),
    ...(files.length > 0 ? { files } : {}),
    ...(attachments.length > 0 ? { attachments } : {}),
  };
}
