// What an `obsidian://` attach request names, which is how a file shared from
// the iOS share sheet reaches a turn (plan-attachments, slice 7a).
import assert from "node:assert/strict";
import { test } from "node:test";

import { SHARE_ACTION, shareRequest } from "../src/share.ts";

const files = ["Attachments/receipt.pdf", "Attachments/shot.png", "Notes/old.md"];
/** When each of `files` was last written, newest last. */
const times = { "Attachments/receipt.pdf": 300, "Attachments/shot.png": 200, "Notes/old.md": 100 };
const vault = { files, modified: (path: string) => times[path as keyof typeof times] ?? 0 };

test("a named file is the one attached", () => {
  assert.deepEqual(shareRequest({ file: "Attachments/shot.png" }, vault), {
    path: "Attachments/shot.png",
  });
});

test("a named file that is not in the vault says so", () => {
  const result = shareRequest({ file: "Attachments/gone.pdf" }, vault);

  assert.ok("problem" in result && result.problem.includes("gone.pdf"));
});

test("a folder attaches the newest file in it", () => {
  // What makes the Shortcut simple: it saves the file, then opens one fixed
  // URL, with no need to put the file's own name into it.
  assert.deepEqual(shareRequest({ folder: "Attachments" }, vault), {
    path: "Attachments/receipt.pdf",
  });
});

test("a folder is matched by its own name, not as a prefix", () => {
  // "Attach" must not match "Attachments/...".
  const result = shareRequest({ folder: "Attach" }, vault);

  assert.ok("problem" in result);
});

test("an empty folder says so rather than attaching nothing", () => {
  const result = shareRequest({ folder: "Attachments" }, { files: [], modified: () => 0 });

  assert.ok("problem" in result && result.problem.includes("Attachments"));
});

test("a folder with a trailing slash is still that folder", () => {
  assert.deepEqual(shareRequest({ folder: "Attachments/" }, vault), {
    path: "Attachments/receipt.pdf",
  });
});

test("the vault root is a usable folder", () => {
  const flat = { files: ["a.pdf", "b.pdf"], modified: (p: string) => (p === "b.pdf" ? 2 : 1) };

  assert.deepEqual(shareRequest({ folder: "/" }, flat), { path: "b.pdf" });
});

test("naming both a file and a folder prefers the file", () => {
  const result = shareRequest({ file: "Notes/old.md", folder: "Attachments" }, vault);

  assert.deepEqual(result, { path: "Notes/old.md" });
});

test("naming neither says what the link needs", () => {
  const result = shareRequest({}, vault);

  assert.ok("problem" in result && result.problem.includes("file"));
});

test("a path that tries to leave the vault is refused", () => {
  // The link comes from outside Obsidian, so it is not trusted: a vault path
  // is relative and cannot climb out of the vault.
  for (const file of ["../../etc/passwd", "/etc/passwd", "Notes/../../out.md"]) {
    const result = shareRequest({ file }, vault);
    assert.ok("problem" in result, file);
  }
});

test("the action is namespaced by the plug-in's id", () => {
  // `obsidian://` actions are global to Obsidian: a plain "attach" would
  // collide with any other plug-in that wanted it.
  assert.equal(SHARE_ACTION, "onprem-jarvis-attach");
});
