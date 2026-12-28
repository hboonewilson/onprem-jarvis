// The Files tab's state, and files riding along with a turn
// (docs/plans/completed/plan-context-tray.md, slice 2).

import assert from "node:assert/strict";
import { test } from "node:test";

import { MAX_TRAY_FILES } from "../../../../web/core/context.js";
import { initialState, reduce } from "../../../../web/core/state.js";

const server = (type, payload, turn = null) => ({ type: "server.message", message: { type, turn, seq: null, payload } });
const snapshot = (extra = {}) =>
  server("files.snapshot", { root: "/r", roots: ["/r", "/v"], epoch: "e1", version: 3, hash: "h3", entries: { "a.md": "file" }, ...extra });

test("files_beforeAnySync_areIdleAndEmpty", () => {
  const { files, open, tab, trayFiles } = initialState();

  assert.deepEqual([files.status, files.root, files.entries, open, tab, trayFiles], ["idle", null, {}, {}, "skills", []]);
});

test("snapshot_replacesTheTree", () => {
  const state = reduce(reduce(initialState(), { type: "files.requested" }), snapshot());

  assert.deepEqual(state.files, {
    status: "ready", root: "/r", roots: ["/r", "/v"], epoch: "e1", version: 3, hash: "h3", entries: { "a.md": "file" },
  });
});

test("snapshot_ofTheSameRoot_keepsOpenFolders_anotherRootClosesThem", () => {
  let state = reduce(reduce(initialState(), snapshot()), { type: "files.folder.toggled", path: "notes" });

  assert.deepEqual(reduce(state, snapshot({ version: 4 })).open, { notes: true });
  assert.deepEqual(reduce(state, snapshot({ root: "/v" })).open, {});
});

test("deltaApplied_recordsTheCheckedTree", () => {
  const state = reduce(reduce(initialState(), snapshot()), { type: "files.delta.applied", version: 4, hash: "h4", entries: { "b.md": "file" } });

  assert.deepEqual([state.files.version, state.files.hash, state.files.entries], [4, "h4", { "b.md": "file" }]);
});

test("rawDelta_leavesStateToTheController", () => {
  const before = reduce(initialState(), snapshot());

  assert.equal(reduce(before, server("files.delta", { root: "/r" })), before);
});

test("filesUnavailable_failsTheTabWithoutAnErrorLine", () => {
  const state = reduce(initialState(), server("error", { code: "files_unavailable", message: "x", retryable: false }));

  assert.equal(state.files.status, "failed");
  assert.equal(state.error, null);
});

test("folderToggled_opensThenCloses", () => {
  const once = reduce(initialState(), { type: "files.folder.toggled", path: "notes" });

  assert.equal(once.open.notes, true);
  assert.equal(reduce(once, { type: "files.folder.toggled", path: "notes" }).open.notes, false);
});

test("trayFiles_toggledRemovedAndCapped", () => {
  let state = initialState();
  for (let i = 0; i <= MAX_TRAY_FILES; i++) state = reduce(state, { type: "tray.file.toggled", path: `/r/f${i}.md` });

  assert.equal(state.trayFiles.length, MAX_TRAY_FILES);
  state = reduce(state, { type: "tray.file.toggled", path: "/r/f0.md" });
  state = reduce(state, { type: "tray.file.removed", path: "/r/f1.md" });
  assert.equal(state.trayFiles.includes("/r/f0.md") || state.trayFiles.includes("/r/f1.md"), false);
  assert.deepEqual(reduce(state, { type: "tray.cleared" }).trayFiles, []);
});

test("turn_carriesTheFilesToItsEntryAndEmptiesTheTray", () => {
  let state = reduce(initialState(), { type: "tray.file.toggled", path: "/r/a.md" });

  state = reduce(state, { type: "turn.started", turn: "t", mode: "voice", skills: [], files: ["/r/a.md"] });
  state = reduce(state, server("transcript", { text: "read it" }, "t"));

  assert.deepEqual(state.trayFiles, []);
  assert.deepEqual(state.entries.at(-1).files, ["/r/a.md"]);
  assert.equal(state.entries.at(-1).skills, undefined);
});

test("trayRestored_putsBackFilesToo", () => {
  const state = reduce(initialState(), { type: "tray.restored", skills: [], files: ["/r/a.md"] });

  assert.deepEqual(state.trayFiles, ["/r/a.md"]);
});

test("sidebarTab_switches", () => {
  assert.equal(reduce(initialState(), { type: "sidebar.tab", tab: "files" }).tab, "files");
});
