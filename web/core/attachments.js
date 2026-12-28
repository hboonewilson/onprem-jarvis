/**
 * Attachments in the tray: files the bridge holds a copy of, for the next turn
 * (docs/plans/completed/plan-attachments.md).
 *
 * An attachment is not a file reference. A reference (`files_state.js`) names a
 * file the agent already has and reads live; an attachment is a copy, which is
 * the only thing that works from a phone, where nothing the user owns has a
 * path on the agent's machine. The two are shown as different chips for the
 * same reason: an edit to a referenced note reaches the agent, and an edit to
 * an attached one does not.
 *
 * Pure handlers, merged into the reducer in `state.js`. Reading the file and
 * sending its bytes is the controller's (`attachment_controls.js`); the state
 * only knows a name, a size, and how far it has got.
 */

/** Uploads one turn may carry (`onprem_jarvis.protocol.MAX_TURN_ATTACHMENTS`). */
export const MAX_TRAY_ATTACHMENTS = 10;

/**
 * The per-file limit assumed until `hello.ack` says otherwise.
 *
 * The store's own default (`DEFAULT_MAX_BYTES`). A bridge whose limit is
 * lower only means an offer is refused there instead of here, which the chip
 * already reports.
 */
export const DEFAULT_ATTACHMENT_BYTES = 25 * 1024 * 1024;

/** @returns {object} The attachment fields of the initial state. */
export function initialAttachments() {
  return {
    // Uploads in the tray, in the order picked. Each is
    // `{ref, id, name, bytes, status, sent, problem?}`, where `status` is
    // "offering" (no id yet), "sending", "stored" or "failed", and `ref` is
    // this client's own token: the bridge echoes it, and it is the only name
    // the client has for a file the bridge refused before issuing an id.
    attachments: [],
    // The ids that went with the current turn, for the user's entry.
    turnAttachments: [],
    // The bridge's per-file limit, from `hello.ack`.
    attachmentLimit: DEFAULT_ATTACHMENT_BYTES,
  };
}

/** `attachments` with `change` applied to the one `match` picks out. */
function patch(attachments, match, change) {
  return attachments.map((one) => (match(one) ? { ...one, ...change } : one));
}

const byRef = (ref) => (one) => one.ref === ref;
const byId = (id) => (one) => one.id === id;

/**
 * Why `file` cannot go in the tray, or null when it can.
 *
 * Checked here as well as on the bridge so a file that cannot be sent is
 * refused before a byte of it moves, and named: the bridge's own refusal
 * knows the size but not which of several files the user just dropped.
 *
 * @param {{name: string, size: number, directory?: boolean}} file The file picked.
 * @param {readonly object[]} attachments What the tray already holds.
 * @param {{maxBytes: number}} limits The bridge's per-file limit, from `hello.ack`.
 * @returns {string|null} What to tell the user, or null.
 */
export function attachmentProblem(file, attachments, { maxBytes }) {
  if (file.directory) {
    return `“${file.name}” is a folder. Attach the files inside it, or add the folder from the Files tab instead.`;
  }
  if (attachments.length >= MAX_TRAY_ATTACHMENTS) {
    return `One message can carry ${MAX_TRAY_ATTACHMENTS} files. Send these first, or remove one.`;
  }
  if (file.size > maxBytes) {
    return `“${file.name}” is too large: ${mib(file.size)} against this bridge's ${mib(maxBytes)} limit.`;
  }
  return null;
}

/** A byte count as whole or one-decimal MiB, for a sentence rather than a table. */
function mib(bytes) {
  const value = bytes / (1024 * 1024);
  return `${value >= 10 ? Math.round(value) : Math.round(value * 10) / 10} MB`;
}

/** Local actions: picking files, how far they have got, and taking them out. */
export const ATTACHMENT_ACTIONS = {
  "attachment.offered": (state, a) => ({
    ...state,
    attachments: [
      ...state.attachments,
      { ref: a.ref, id: null, name: a.name, bytes: a.bytes, status: "offering", sent: 0 },
    ],
  }),
  "attachment.progress": (state, a) => ({
    ...state,
    attachments: patch(state.attachments, byRef(a.ref), { sent: a.sent }),
  }),
  "attachment.failed": (state, a) => ({
    ...state,
    attachments: patch(state.attachments, byRef(a.ref), { status: "failed", problem: a.problem }),
  }),
  "attachment.removed": (state, a) => ({
    ...state,
    attachments: state.attachments.filter((one) => one.ref !== a.ref),
  }),
};

/** The bridge took the file: it has an id now, and the bytes can go. */
function onAccepted(state, message) {
  const { ref, id } = message.payload;
  return {
    ...state,
    attachments: patch(state.attachments, byRef(ref), { id, status: "sending" }),
  };
}

/** The upload is on disk, under the name the bridge chose for it. */
function onStored(state, message) {
  const { id, name, bytes } = message.payload;
  return {
    ...state,
    attachments: patch(state.attachments, byId(id), { name, bytes, sent: bytes, status: "stored" }),
  };
}

/** One file will not be taken. The others are unaffected. */
function onRefused(state, message) {
  const { ref, message: problem } = message.payload;
  return {
    ...state,
    attachments: patch(state.attachments, byRef(ref), { status: "failed", problem }),
  };
}

/** Server messages about attachments. */
export const ATTACHMENT_MESSAGES = {
  "attachment.accepted": onAccepted,
  "attachment.stored": onStored,
  "attachment.refused": onRefused,
};

/**
 * The ids a turn starting now can carry: the stored ones, in tray order.
 *
 * An upload still going cannot go with a turn — the bridge refuses an id that
 * is still arriving, and the turn would end saying so — and neither can a
 * refused one, which has no id at all.
 *
 * @param {readonly object[]} attachments From `state.attachments`.
 * @returns {string[]} Attachment ids.
 */
export function readyAttachments(attachments) {
  return attachments.filter((one) => one.status === "stored").map((one) => one.id);
}
