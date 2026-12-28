// The Files tab's light tree in the browser: applying deltas, checking the
// hash against the bridge's, and the rows to show (docs/plans/completed/plan-context-tray.md).

import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { test } from "node:test";

import { applyPatch, compareCodePoints, MAX_ROWS, treeHash, treeRows } from "../../../../web/core/files.js";

const sha = (text) => createHash("sha256").update(text, "utf8").digest("hex");

test("treeHash_matchesTheBridgesFormat", async () => {
  // onprem_jarvis.bridge.file_scan.tree_hash: sorted `path NUL kind LF` lines.
  assert.equal(await treeHash({ "b.md": "file", a: "dir" }), sha("a\0dir\nb.md\0file\n"));
});

test("treeHash_sortsByCodePointLikePython", async () => {
  const entries = { "\u{1F600}.md": "file", "～.md": "file" };

  assert.equal(await treeHash(entries), sha("～.md\0file\n\u{1F600}.md\0file\n"));
});

test("compareCodePoints_ordersAstralAfterHighBmp", () => {
  assert.ok(compareCodePoints("～", "\u{1F600}") < 0);
  assert.ok(compareCodePoints("ab", "a") > 0);
  assert.equal(compareCodePoints("x", "x"), 0);
});

test("applyPatch_addsRemovesReplacesAndMovesWithoutTouchingTheInput", () => {
  const before = { "a.md": "file", "x~y": "dir", old: "file" };
  const patch = [
    { op: "add", path: "/notes~1n.md", value: "file" },
    { op: "remove", path: "/a.md" },
    { op: "replace", path: "/x~0y", value: "file" },
    { op: "move", from: "/old", path: "/new" },
  ];

  assert.deepEqual(applyPatch(before, patch), { "notes/n.md": "file", "x~y": "file", new: "file" });
  assert.deepEqual(before, { "a.md": "file", "x~y": "dir", old: "file" });
});

for (const [name, op] of [
  ["removeOfAMissingEntry", { op: "remove", path: "/gone" }],
  ["replaceOfAMissingEntry", { op: "replace", path: "/gone", value: "file" }],
  ["moveFromAMissingEntry", { op: "move", from: "/gone", path: "/x" }],
  ["anUnknownOp", { op: "copy", from: "/a", path: "/b" }],
  ["aPointerWithoutTheSlash", { op: "add", path: "a", value: "file" }],
]) {
  test(`applyPatch_${name}_throwsSoTheTreeIsResynced`, () => {
    assert.throws(() => applyPatch({ a: "file" }, [op]));
  });
}

const ENTRIES = {
  "README.md": "file",
  notes: "dir",
  "notes/ideas.md": "file",
  "notes/2026": "dir",
  "notes/2026/standup.md": "file",
  src: "dir",
  "src/app.js": "file",
};

const shape = (rows) => rows.map((r) => `${"  ".repeat(r.depth)}${r.kind === "dir" ? (r.expanded ? "v " : "> ") : ""}${r.name}`);

test("treeRows_closed_showsTheTopLevelFoldersFirstThenFiles", () => {
  const { rows } = treeRows(ENTRIES, {}, "");

  assert.deepEqual(shape(rows), ["> notes", "> src", "README.md"]);
});

test("treeRows_openFolders_showTheirChildren", () => {
  const { rows } = treeRows(ENTRIES, { notes: true, "notes/2026": true }, "");

  assert.deepEqual(shape(rows), ["v notes", "  v 2026", "    standup.md", "  ideas.md", "> src", "README.md"]);
  assert.deepEqual(rows[2], { path: "notes/2026/standup.md", name: "standup.md", depth: 2, kind: "file", expanded: false });
});

test("treeRows_filter_showsMatchingFilesWithTheirFoldersOpen", () => {
  const { rows } = treeRows(ENTRIES, {}, "STAND");

  assert.deepEqual(shape(rows), ["v notes", "  v 2026", "    standup.md"]);
});

test("treeRows_filter_matchesThePathToo", () => {
  assert.deepEqual(shape(treeRows(ENTRIES, {}, "src/").rows), ["v src", "  app.js"]);
});

test("treeRows_manyMatches_areCappedAndSaySo", () => {
  const many = Object.fromEntries(Array.from({ length: MAX_ROWS + 5 }, (_, i) => [`f${i}.md`, "file"]));

  const { rows, truncated } = treeRows(many, {}, "f");

  assert.equal(rows.length, MAX_ROWS);
  assert.equal(truncated, true);
});
