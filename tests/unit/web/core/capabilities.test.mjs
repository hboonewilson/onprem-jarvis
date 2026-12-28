// What the backend declares it can do, from `hello.ack` (docs/plans/completed/plan-open-source.md,
// slice 4). A backend that lists no skills and opens no files must not leave
// the page offering tabs that can never hold anything.

import assert from "node:assert/strict";
import { test } from "node:test";

import { availableTab } from "../../../../web/core/context.js";
import { initialState, reduce } from "../../../../web/core/state.js";
import { appRig } from "./controller_rig.mjs";

const server = (type, payload, turn = null) => ({ type: "server.message", message: { type, turn, seq: null, payload } });

function acked(payload) {
  const open = reduce(initialState(), { type: "connection.changed", status: "open" });
  return reduce(open, server("hello.ack", { ready: true, ...payload }));
}

test("capabilities_beforeAnyAck_assumeSkillsAndFilesButNotAttachments", () => {
  // Skills and files, so a bridge too old to declare anything behaves as
  // before. Not attachments: no bridge older than v11 has a store, and a v11
  // bridge always declares them, so assuming one could only offer a
  // paperclip that does not work.
  assert.deepEqual(initialState().capabilities, { skills: true, files: true, attachments: false });
});

test("helloAck_declaringCapabilities_recordsThem", () => {
  const state = acked({ capabilities: { skills: false, files: true } });

  assert.deepEqual(state.capabilities, { skills: false, files: true });
});

test("helloAck_withoutCapabilities_keepsWhatWasAssumed", () => {
  const state = reduce(acked({ capabilities: { skills: false, files: false } }), server("hello.ack", { ready: true }));

  assert.deepEqual(state.capabilities, { skills: false, files: false });
});

test("helloAck_withoutSkills_movesTheSidebarOffTheSkillsTab", () => {
  const state = acked({ capabilities: { skills: false, files: true } });

  assert.equal(state.tab, "files");
});

test("helloAck_withNeither_leavesTheTabAloneBecauseNothingShows", () => {
  const state = acked({ capabilities: { skills: false, files: false } });

  assert.equal(state.tab, "skills");
});

test("helloAck_withSkills_keepsTheFilesTabTheUserChose", () => {
  let state = acked({ capabilities: { skills: true, files: true } });
  state = reduce(state, { type: "sidebar.tab", tab: "files" });
  state = reduce(state, server("hello.ack", { ready: true, capabilities: { skills: true, files: true } }));

  assert.equal(state.tab, "files");
});

test("tab_notDeclared_isRefusedRatherThanShownEmpty", () => {
  const state = reduce(acked({ capabilities: { skills: true, files: false } }), { type: "sidebar.tab", tab: "files" });

  assert.equal(state.tab, "skills");
});

test("availableTab_prefersTheAskedForTabThenWhateverIsDeclared", () => {
  assert.equal(availableTab("files", { skills: true, files: true }), "files");
  assert.equal(availableTab("files", { skills: true, files: false }), "skills");
  assert.equal(availableTab("skills", { skills: false, files: true }), "files");
  assert.equal(availableTab("skills", { skills: false, files: false }), "skills");
});

test("lostConnection_keepsCapabilitiesSoTabsDoNotFlashBackWhileReconnecting", () => {
  const state = reduce(acked({ capabilities: { skills: false, files: false } }), {
    type: "connection.changed",
    status: "reconnecting",
  });

  assert.deepEqual(state.capabilities, { skills: false, files: false });
});

const ack = (controller, capabilities) =>
  controller.onServerMessage({ type: "hello.ack", turn: null, seq: null, payload: { ready: true, capabilities } });
const sentOf = (transport, type) => transport.sent.filter((m) => m.type === type);

test("bridgeReady_withoutSkills_doesNotAskForAListThatIsAlwaysEmpty", () => {
  // The rig connects against a bridge that declares nothing, so it has already
  // asked once; what matters is that an ack declaring no skills asks no more.
  const { controller, transport } = appRig();

  ack(controller, { skills: false, files: true });

  assert.equal(sentOf(transport, "skills.list").length, 0);
});

test("bridgeReady_declaringSkills_stillAsksForThem", () => {
  const { controller, transport } = appRig();

  ack(controller, { skills: true, files: false });

  assert.equal(sentOf(transport, "skills.list").length, 1);
});

test("showTab_files_withoutFiles_neitherSwitchesNorSyncs", () => {
  const { controller, transport } = appRig();
  ack(controller, { skills: true, files: false });

  controller.showTab("files");

  assert.equal(controller.state.tab, "skills");
  assert.equal(sentOf(transport, "files.sync").length, 0);
});
