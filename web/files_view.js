/**
 * The Files tab as the page shows it: root picker, tree rows, and why the
 * tree may be empty (docs/plans/completed/plan-context-tray.md).
 *
 * `filesViewModel(state)` is pure; `renderFiles(vm, el)` copies it into the
 * page. File names are set with `textContent`, never parsed as HTML.
 */

import { MAX_ROWS, MAX_TRAY_FILES, treeRows } from "./core/index.js";

const nameOf = (path) => path.slice(path.lastIndexOf("/") + 1);

// The rows depend only on these; state changes many times a second while audio plays.
let cached = { entries: null, open: null, query: null, result: null };

function rowsOf(entries, open, query) {
  if (cached.entries !== entries || cached.open !== open || cached.query !== query) {
    cached = { entries, open, query, result: treeRows(entries, open, query) };
  }
  return cached.result;
}

function noteOf(files, rows, truncated, query) {
  if (files.status === "failed") return "Files are not set up on the bridge, or this folder is not shared.";
  if (files.root === null) return "Loading files…";
  if (Object.keys(files.entries).length === 0) return "This folder is empty.";
  if (rows.length === 0) return query.trim() === "" ? null : "No files match.";
  return truncated ? `Showing the first ${MAX_ROWS} matches; type more to narrow them.` : null;
}

/**
 * @param {object} state From `state.js`.
 * @returns {object} The tab, the filter's placeholder, roots, rows and note.
 */
export function filesViewModel(state) {
  const { files, trayFiles } = state;
  const { rows, truncated } = rowsOf(files.entries, state.open, state.query);
  const full = trayFiles.length >= MAX_TRAY_FILES;
  return {
    tab: state.tab,
    placeholder: state.tab === "files" ? "Filter files" : "Filter skills",
    roots: files.roots.map((root) => ({ root, label: nameOf(root), selected: root === files.root })),
    rows: rows.map((row) => {
      const absolute = `${files.root}/${row.path}`;
      // What goes in the tray: a folder, a place, ends in a slash.
      const pick = row.kind === "dir" ? `${absolute}/` : absolute;
      const added = trayFiles.includes(pick);
      return { ...row, absolute, pick, added, disabled: full && !added };
    }),
    note: noteOf(files, rows, truncated, state.query),
  };
}

/** A row: the main button opens a folder or picks a file; a folder's "+" picks the folder. */
function renderRow(template, row) {
  const node = template.content.firstElementChild.cloneNode(true);
  node.dataset.kind = row.kind;
  node.dataset.added = String(row.added);
  node.style.setProperty("--depth", String(row.depth));
  const main = node.querySelector(".row-main");
  main.title = row.absolute;
  if (row.kind === "dir") {
    main.dataset.path = row.path;
    main.setAttribute("aria-expanded", String(row.expanded));
  } else {
    main.dataset.path = row.pick;
    main.disabled = row.disabled;
    main.setAttribute("aria-pressed", String(row.added));
  }
  const add = node.querySelector(".row-add");
  add.hidden = row.kind !== "dir";
  add.dataset.add = row.pick;
  add.disabled = row.disabled;
  add.setAttribute("aria-pressed", String(row.added));
  add.setAttribute("aria-label", `${row.added ? "Remove" : "Add"} folder ${row.name}`);
  node.querySelector(".row-name").textContent = row.name;
  node.querySelector(".row-tag").textContent = row.added ? "Added" : "";
  return node;
}

function renderRoots(select, roots, doc) {
  const key = JSON.stringify(roots);
  if (select.dataset.key === key) return;
  select.dataset.key = key;
  select.replaceChildren(
    ...roots.map(({ root, label, selected }) => {
      const option = doc.createElement("option");
      option.value = root;
      option.textContent = label;
      option.selected = selected;
      return option;
    }),
  );
}

/**
 * Copy the Files view model into the page. Verified manually in a browser.
 *
 * @param {object} vm From `filesViewModel`.
 * @param {Record<string, HTMLElement>} el Elements from `index.html`, by `data-role`.
 */
export function renderFiles(vm, el) {
  el.app.dataset.tab = vm.tab;
  el["tab-skills"].setAttribute("aria-pressed", String(vm.tab === "skills"));
  el["tab-files"].setAttribute("aria-pressed", String(vm.tab === "files"));
  el["skills-filter"].placeholder = vm.placeholder;
  el["skills-filter"].setAttribute("aria-label", vm.placeholder);
  renderRoots(el["files-root"], vm.roots, el.app.ownerDocument);
  el["files-note"].hidden = vm.note === null;
  el["files-note"].textContent = vm.note ?? "";
  const list = el["files-list"];
  const key = JSON.stringify(vm.rows);
  if (list.dataset.key !== key) {
    list.dataset.key = key;
    list.replaceChildren(...vm.rows.map((row) => renderRow(el["row-template"], row)));
  }
}
