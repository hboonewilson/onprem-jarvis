// The Obsidian vault: the bridge names its folder in hello.ack, and a note's
// vault-relative path becomes the path the agent reads.

import assert from "node:assert/strict";
import { test } from "node:test";

import { initialState, reduce } from "../../../../web/core/state.js";
import { vaultPath } from "../../../../web/core/vault.js";

const ack = (state, payload) =>
  reduce(state, { type: "server.message", message: { type: "hello.ack", turn: null, seq: null, payload } });

test("initialState_hasNoVaultRoot", () => {
  assert.equal(initialState().vaultRoot, null);
});

test("helloAck_setsTheVaultRoot", () => {
  assert.equal(ack(initialState(), { ready: true, vault_root: "/data/vault" }).vaultRoot, "/data/vault");
});

test("helloAck_withoutAVaultRoot_keepsTheOneThisConnectionWasGiven", () => {
  // The bridge's "ready again" ack, on the same connection, names no vault.
  const state = ack(initialState(), { ready: false, vault_root: "/data/vault" });

  assert.equal(ack(state, { ready: true }).vaultRoot, "/data/vault");
});

test("connectionLost_forgetsTheVaultRootUntilTheNextHello", () => {
  const state = ack(initialState(), { ready: true, vault_root: "/data/vault" });

  assert.equal(reduce(state, { type: "connection.changed", status: "reconnecting" }).vaultRoot, null);
});

test("vaultPath_joinsANoteOntoTheRoot", () => {
  assert.equal(vaultPath("/data/vault", "Projects/Jarvis.md"), "/data/vault/Projects/Jarvis.md");
});

test("vaultPath_aFolderEndsInASlash", () => {
  assert.equal(vaultPath("/data/vault/", "Projects", { folder: true }), "/data/vault/Projects/");
});

test("vaultPath_withoutARoot_isNull", () => {
  assert.equal(vaultPath(null, "Projects/Jarvis.md"), null);
});

test("vaultPath_refusesPathsThatLeaveTheVault", () => {
  for (const bad of ["", "/", "../secrets.md", "Projects/../../x.md", "/etc/passwd", "a/./b.md"]) {
    assert.equal(vaultPath("/data/vault", bad), null, bad);
  }
});

test("vaultPath_theVaultItselfIsAFolder", () => {
  assert.equal(vaultPath("/data/vault", "/", { folder: true }), "/data/vault/");
});
