// Controller: the Files tab. Sync on first use, deltas checked in order
// (gap or hash mismatch: a fresh snapshot), files riding with a turn.

import assert from "node:assert/strict";
import { test } from "node:test";

import { treeHash } from "../../../../web/core/files.js";
import { appRig as setup } from "./controller_rig.mjs";

const ENTRIES = { "a.md": "file" };
const syncs = (transport) => transport.sent.filter((m) => m.type === "files.sync").map((m) => m.payload);
const message = (type, payload) => ({ type, turn: null, seq: null, payload });

async function synced() {
  const rig = setup();
  rig.controller.showTab("files");
  const hash = await treeHash(ENTRIES);
  rig.controller.onServerMessage(
    message("files.snapshot", { root: "/r", roots: ["/r", "/v"], epoch: "e1", version: 3, hash, entries: ENTRIES }),
  );
  rig.transport.sent.length = 0;
  return rig;
}

async function delta(controller, { base = 3, patch = [{ op: "add", path: "/b.md", value: "file" }], hash, ...rest } = {}) {
  const entries = { ...ENTRIES, "b.md": "file" };
  const payload = { root: "/r", epoch: "e1", base, version: base + 1, hash: hash ?? (await treeHash(entries)), patch, ...rest };
  controller.onServerMessage(message("files.delta", payload));
  await controller.filesQueue;
}

test("showTabFiles_syncsTheDefaultRootOnce", () => {
  const { controller, transport } = setup();

  controller.showTab("files");
  controller.showTab("skills");
  controller.showTab("files");

  assert.deepEqual(syncs(transport), [{}]);
  assert.equal(controller.state.tab, "files");
});

test("showTabSkills_neverSyncsFiles", () => {
  const { controller, transport } = setup();

  controller.showTab("skills");

  assert.deepEqual(syncs(transport), []);
});

test("delta_fromTheHeldVersionWithAMatchingHash_isApplied", async () => {
  const { controller } = await synced();

  await delta(controller);

  assert.deepEqual(controller.state.files.entries, { "a.md": "file", "b.md": "file" });
  assert.equal(controller.state.files.version, 4);
});

test("delta_alreadyHeld_isIgnored", async () => {
  const { controller, transport } = await synced();

  await delta(controller, { base: 2 });

  assert.equal(controller.state.files.version, 3);
  assert.deepEqual(syncs(transport), []);
});

test("delta_afterAGap_resyncsFromASnapshot", async () => {
  const { controller, transport, log } = await synced();

  await delta(controller, { base: 5 });

  assert.deepEqual(syncs(transport), [{ root: "/r" }]);
  assert.equal(log.named("web.files.resync")[0].fields.outcome, "gap");
});

test("delta_whoseHashDoesNotMatch_resyncs", async () => {
  const { controller, transport, log } = await synced();

  await delta(controller, { hash: "nope" });

  assert.equal(controller.state.files.version, 3, "the unchecked tree is not kept");
  assert.deepEqual(syncs(transport), [{ root: "/r" }]);
  assert.equal(log.named("web.files.resync")[0].fields.outcome, "mismatch");
});

test("delta_thatDoesNotFitTheTree_resyncs", async () => {
  const { controller, log } = await synced();

  await delta(controller, { patch: [{ op: "remove", path: "/gone.md" }] });

  assert.equal(log.named("web.files.resync")[0].fields.outcome, "unfit");
});

test("delta_forAnotherRootOrRun_isIgnored", async () => {
  const { controller, transport } = await synced();

  await delta(controller, { root: "/v" });
  await delta(controller, { epoch: "e0" });

  assert.equal(controller.state.files.version, 3);
  assert.deepEqual(syncs(transport), []);
});

test("twoDeltasInARow_bothApplyInOrder", async () => {
  const { controller } = await synced();
  const second = { ...ENTRIES, "b.md": "file", "c.md": "file" };

  controller.onServerMessage(
    message("files.delta", { root: "/r", epoch: "e1", base: 3, version: 4, hash: await treeHash({ ...ENTRIES, "b.md": "file" }), patch: [{ op: "add", path: "/b.md", value: "file" }] }),
  );
  controller.onServerMessage(
    message("files.delta", { root: "/r", epoch: "e1", base: 4, version: 5, hash: await treeHash(second), patch: [{ op: "add", path: "/c.md", value: "file" }] }),
  );
  await controller.filesQueue;

  assert.deepEqual(controller.state.files.entries, second);
});

test("reconnect_catchesUpFromTheHeldVersion", async () => {
  const { controller, transport } = await synced();

  controller.onServerMessage(message("hello.ack", { ready: true }));

  assert.deepEqual(syncs(transport), [{ root: "/r", epoch: "e1", version: 3 }]);
});

test("pickRoot_asksForAFreshSnapshotOfThatRoot", async () => {
  const { controller, transport } = await synced();

  controller.pickRoot("/v");

  assert.deepEqual(syncs(transport), [{ root: "/v" }]);
});

test("pickRoot_theCurrentOne_doesNothing", async () => {
  const { controller, transport } = await synced();

  controller.pickRoot("/r");

  assert.deepEqual(syncs(transport), []);
});

test("textTurn_carriesTheTraysFiles", () => {
  const { controller, transport } = setup();
  controller.toggleFile("/r/a.md");

  controller.sendText("summarize");

  const begin = transport.sent.find((m) => m.type === "turn.begin");
  assert.deepEqual(begin.payload.context, { files: ["/r/a.md"] });
  assert.deepEqual(controller.state.entries.at(-1).files, ["/r/a.md"]);
});

test("turnThatCouldNotStart_keepsItsFilesInTheTray", async () => {
  const { controller, transport } = setup();
  controller.toggleFile("/r/a.md");
  transport.open = false;

  controller.sendText("summarize");
  await new Promise((resolve) => setImmediate(resolve));

  assert.deepEqual(controller.state.trayFiles, ["/r/a.md"]);
});

test("removeFile_takesItOutOfTheTray", () => {
  const { controller } = setup();
  controller.toggleFile("/r/a.md");

  controller.removeFile("/r/a.md");
  controller.toggleFolder("notes");

  assert.deepEqual([controller.state.trayFiles, controller.state.open], [[], { notes: true }]);
});
