/**
 * The Files tab's light tree in the browser: names and kinds under a root,
 * kept in step with the bridge by versioned deltas (JSON Patch, RFC 6902)
 * and checked by hash (docs/plans/completed/plan-context-tray.md, "Sync").
 *
 * Pure, except `treeHash`, which uses Web Crypto.
 */

/** Rows shown at most; a broad filter says it stopped there. */
export const MAX_ROWS = 300;

/** Compare by Unicode code point, as Python sorts `str`; `<` compares UTF-16 units. */
export function compareCodePoints(a, b) {
  let i = 0;
  while (i < a.length && i < b.length) {
    const x = a.codePointAt(i);
    const y = b.codePointAt(i);
    if (x !== y) return x - y;
    i += x > 0xffff ? 2 : 1;
  }
  return a.length - b.length;
}

/**
 * SHA-256 hex of the canonical tree: `path NUL kind LF` for every entry,
 * sorted by code point. Matches `onprem_jarvis.bridge.file_scan.tree_hash`.
 *
 * @param {Record<string, "dir"|"file">} entries
 * @returns {Promise<string>}
 */
export async function treeHash(entries) {
  const lines = Object.keys(entries)
    .sort(compareCodePoints)
    .map((path) => `${path}\0${entries[path]}\n`)
    .join("");
  const digest = await globalThis.crypto.subtle.digest("SHA-256", new TextEncoder().encode(lines));
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** The entry a JSON Pointer (RFC 6901) names: `/a~1b.md` is `a/b.md`. */
function entryOf(pointer) {
  if (typeof pointer !== "string" || !pointer.startsWith("/")) throw new Error(`Bad pointer ${pointer}.`);
  return pointer.slice(1).replaceAll("~1", "/").replaceAll("~0", "~");
}

function present(entries, path) {
  if (!Object.hasOwn(entries, path)) throw new Error("Patch names an entry the tree does not have.");
}

const OPS = {
  add: (entries, op) => {
    entries[entryOf(op.path)] = op.value;
  },
  remove: (entries, op) => {
    const path = entryOf(op.path);
    present(entries, path);
    delete entries[path];
  },
  replace: (entries, op) => {
    const path = entryOf(op.path);
    present(entries, path);
    entries[path] = op.value;
  },
  move: (entries, op) => {
    const from = entryOf(op.from);
    present(entries, from);
    const value = entries[from];
    delete entries[from];
    entries[entryOf(op.path)] = value;
  },
};

/**
 * Apply a delta's patch to a copy of `entries`.
 *
 * @throws {Error} When the patch does not fit the tree: the caller resyncs.
 */
export function applyPatch(entries, patch) {
  const next = { ...entries };
  for (const op of patch) {
    const apply = OPS[op.op];
    if (apply === undefined) throw new Error(`Unsupported patch op ${op.op}.`);
    apply(next, op);
  }
  return next;
}

const parentOf = (path) => (path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : "");
const nameOf = (path) => path.slice(path.lastIndexOf("/") + 1);

/** Folders first, then files, each by name. */
function childrenIndex(entries) {
  const children = new Map();
  for (const path of Object.keys(entries)) {
    const parent = parentOf(path);
    if (!children.has(parent)) children.set(parent, []);
    children.get(parent).push(path);
  }
  for (const list of children.values()) {
    list.sort((a, b) => (entries[a] === entries[b] ? compareCodePoints(nameOf(a), nameOf(b)) : entries[a] === "dir" ? -1 : 1));
  }
  return children;
}

/** The folders that hold a matching file, and the matches. */
function filtered(entries, query) {
  const shown = new Set();
  for (const [path, kind] of Object.entries(entries)) {
    if (kind !== "file" || !path.toLowerCase().includes(query)) continue;
    for (let at = path; at !== ""; at = parentOf(at)) shown.add(at);
  }
  return shown;
}

/**
 * The rows the Files tab shows: open folders' children, or with a filter,
 * the matching files inside their (opened) folders.
 *
 * @param {Record<string, "dir"|"file">} entries
 * @param {Record<string, boolean>} open Folders the user opened.
 * @param {string} query The filter box, as typed.
 * @returns {{rows: {path, name, depth, kind, expanded}[], truncated: boolean}}
 */
export function treeRows(entries, open, query) {
  const needle = query.trim().toLowerCase();
  const shown = needle === "" ? null : filtered(entries, needle);
  const children = childrenIndex(entries);
  const rows = [];
  const visit = (parent, depth) => {
    for (const path of children.get(parent) ?? []) {
      if (shown !== null && !shown.has(path)) continue;
      if (rows.length === MAX_ROWS) return false;
      const kind = entries[path];
      const expanded = kind === "dir" && (shown !== null || open[path] === true);
      rows.push({ path, name: nameOf(path), depth, kind, expanded });
      if (expanded && visit(path, depth + 1) === false) return false;
    }
    return true;
  };
  return { rows, truncated: visit("", 0) === false };
}
