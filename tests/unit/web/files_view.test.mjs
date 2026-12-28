// The Files tab as the page shows it (docs/plans/completed/plan-context-tray.md, slice 2).

import assert from "node:assert/strict";
import { test } from "node:test";

import { filesViewModel } from "../../../web/files_view.js";
import { initialState } from "../../../web/core/state.js";

const ENTRIES = { notes: "dir", "notes/a.md": "file", "b.md": "file" };
const ready = (extra = {}) => ({
  ...initialState(),
  tab: "files",
  files: { status: "ready", root: "/data/vault", roots: ["/data/repos", "/data/vault"], epoch: "e", version: 1, hash: "h", entries: ENTRIES },
  ...extra,
});

test("roots_areOfferedByFolderNameWithTheCurrentOneSelected", () => {
  assert.deepEqual(filesViewModel(ready()).roots, [
    { root: "/data/repos", label: "repos", selected: false },
    { root: "/data/vault", label: "vault", selected: true },
  ]);
});

test("rows_carryAbsolutePathsAndWhetherEachFileIsInTheTray", () => {
  const vm = filesViewModel(ready({ open: { notes: true }, trayFiles: ["/data/vault/notes/a.md"] }));

  assert.deepEqual(vm.rows, [
    { path: "notes", absolute: "/data/vault/notes", pick: "/data/vault/notes/", name: "notes", depth: 0, kind: "dir", expanded: true, added: false, disabled: false },
    { path: "notes/a.md", absolute: "/data/vault/notes/a.md", pick: "/data/vault/notes/a.md", name: "a.md", depth: 1, kind: "file", expanded: false, added: true, disabled: false },
    { path: "b.md", absolute: "/data/vault/b.md", pick: "/data/vault/b.md", name: "b.md", depth: 0, kind: "file", expanded: false, added: false, disabled: false },
  ]);
});

test("filter_usesTheSharedQuery", () => {
  assert.deepEqual(filesViewModel(ready({ query: "a.md" })).rows.map((r) => r.name), ["notes", "a.md"]);
});

test("note_saysWhyTheTreeIsEmpty", () => {
  const note = (extra) => filesViewModel({ ...ready(), ...extra }).note;

  assert.equal(note({ files: { ...ready().files, status: "loading", entries: {}, root: null } }), "Loading files…");
  assert.match(note({ files: { ...ready().files, status: "failed" } }), /not set up|not shared/i);
  assert.equal(note({ files: { ...ready().files, entries: {} } }), "This folder is empty.");
  assert.equal(note({ query: "zzz" }), "No files match.");
  assert.equal(note({}), null);
});

test("manyMatches_sayTheListStopped", () => {
  const entries = Object.fromEntries(Array.from({ length: 400 }, (_, i) => [`f${i}.md`, "file"]));

  assert.match(filesViewModel(ready({ files: { ...ready().files, entries }, query: "f" })).note, /first 300/);
});

test("fullTray_disablesFilesNotInIt", () => {
  const trayFiles = Array.from({ length: 20 }, (_, i) => `/x/${i}`);

  assert.equal(filesViewModel(ready({ trayFiles })).rows.at(-1).disabled, true);
});

test("tabs_sayWhichShows", () => {
  assert.deepEqual(filesViewModel(ready()).tab, "files");
  assert.equal(filesViewModel(ready({ tab: "skills" })).placeholder, "Filter skills");
  assert.equal(filesViewModel(ready()).placeholder, "Filter files");
});

test("folders_arePickedAsAPlace_theirPathEndingInASlash", () => {
  const vm = filesViewModel(ready({ trayFiles: ["/data/vault/notes/"] }));

  const folder = vm.rows.find((r) => r.kind === "dir");
  assert.equal(folder.pick, "/data/vault/notes/");
  assert.equal(folder.added, true);
});

test("fullTray_disablesAddingFoldersToo", () => {
  const trayFiles = Array.from({ length: 20 }, (_, i) => `/x/${i}`);

  assert.equal(filesViewModel(ready({ trayFiles })).rows.find((r) => r.kind === "dir").disabled, true);
});
