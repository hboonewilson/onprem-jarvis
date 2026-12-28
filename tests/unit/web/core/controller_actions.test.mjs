// Controller: the `web.ui.*` events, one per public method a shell's control
// calls. They record what the user did, not what came of it, so a tap that was
// refused still logs — that is the fault these were written for
// (docs/plans/active/plan-client-diagnostics.md, slice 6).

import assert from "node:assert/strict";
import { test } from "node:test";

import { appRig as setup } from "./controller_rig.mjs";

/** The fields of the one `name` event logged, asserting there was exactly one. */
function only(log, name) {
  const [one, ...rest] = log.named(name);
  assert.ok(one !== undefined, `no ${name} was logged`);
  assert.deepEqual(rest, [], `${name} was logged more than once`);
  assert.equal(one.level, "info");
  return one.fields;
}

const CAPABLE = { skills: true, files: true, attachments: true };

/** A connected controller whose bridge declared an attachment store. */
function rigWithStore() {
  const rig = setup();
  rig.controller.onServerMessage({
    type: "hello.ack",
    turn: null,
    seq: null,
    payload: { ready: true, capabilities: CAPABLE, max_attachment_bytes: 1024 },
  });
  return rig;
}

function fakeFile(name, size) {
  return { name, size, slice: () => ({ bytes: () => Promise.resolve(new Uint8Array(size)) }) };
}

test("tapMain_ready_logsTheTapWithTheActionItResolvedTo", async () => {
  const { controller, log } = setup();

  await controller.tapMain();

  assert.deepEqual(only(log, "web.ui.main.tapped"), { action: "talk", disabled: false, turn: null });
});

test("tapMain_listening_logsTheSendAction", async () => {
  const { controller, log } = setup();
  await controller.tapMain();
  log.events.length = 0;

  await controller.tapMain();

  assert.deepEqual(only(log, "web.ui.main.tapped"), { action: "send", disabled: false, turn: "t-1" });
});

test("tapMain_offline_logsTheTapAsDisabledRatherThanNothingAtAll", async () => {
  const { controller, log } = setup();
  controller.onConnection("closed");
  log.events.length = 0;

  await controller.tapMain();

  assert.deepEqual(only(log, "web.ui.main.tapped"), { action: "talk", disabled: true, turn: null });
});

test("tapMain_speaking_logsTheInterruptAction", async () => {
  const { controller, log } = setup();
  controller.onSpeaking(true);
  log.events.length = 0;

  await controller.tapMain();

  assert.equal(only(log, "web.ui.main.tapped").action, "interrupt");
});

test("toggleMicMute_tapped_logsTheMuteItLeftTheMicIn", () => {
  const { controller, log } = setup();

  controller.toggleMicMute();

  assert.deepEqual(only(log, "web.ui.mic.mute.toggled"), { app_muted: true });
});

test("toggleVoice_tapped_logsTheVolumeItSet", () => {
  const { controller, log } = setup();

  controller.toggleVoice();

  assert.deepEqual(only(log, "web.ui.voice.toggled"), { volume: 0 });
});

test("sendText_typed_logsHowManyCharactersAndNeverTheText", () => {
  const { controller, log } = setup();

  controller.sendText("  what time is it  ");

  assert.deepEqual(only(log, "web.ui.text.sent"), { chars: 15 });
});

test("sendText_blank_logsTheSendThatWentNowhere", () => {
  const { controller, log } = setup();

  controller.sendText("   ");

  assert.deepEqual(only(log, "web.ui.text.sent"), { chars: 0 });
});

test("attachFile_picked_logsTheSizeAndNeverTheName", async () => {
  const { controller, log } = rigWithStore();

  await controller.attachFile(fakeFile("tax-return.pdf", 2048));

  assert.deepEqual(only(log, "web.ui.file.attached"), { bytes: 2048 });
});

test("attachFile_whereTheBridgeHasNoStore_stillLogsTheAttempt", async () => {
  const { controller, log } = setup();

  await controller.attachFile(fakeFile("notes.md", 12));

  assert.deepEqual(only(log, "web.ui.file.attached"), { bytes: 12 });
});

test("toggleSkill_tapped_logsHowManySkillsAreInTheTray", () => {
  const { controller, log } = setup();

  controller.toggleSkill("research");

  assert.deepEqual(only(log, "web.ui.skill.toggled"), { skills: 1 });
});

test("toggleFile_tapped_logsHowManyNotesAreInTheTrayAndNeverThePath", () => {
  const { controller, log } = setup();

  controller.toggleFile("/data/vault/secret plans.md");

  assert.deepEqual(only(log, "web.ui.note.toggled"), { files: 1 });
});

test("playLastReply_tapped_logsTheReplayWithItsTurn", () => {
  const { controller, log } = setup();
  controller.sendText("hi");
  controller.onServerMessage({ type: "reply.segment", turn: "t-1", seq: 2, payload: { segment: 0, text: "Done." } });
  log.events.length = 0;

  controller.playLastReply();

  assert.deepEqual(only(log, "web.ui.reply.replayed"), { turn: "t-1" });
});

test("endSession_tapped_logsTheEnd", async () => {
  const { controller, log } = setup();

  await controller.endSession();

  assert.deepEqual(only(log, "web.ui.session.ended"), { turn: null });
});

test("togglePast_tapped_logsWhetherTheListIsOpenAfterwards", async () => {
  const { controller, log } = setup();

  await controller.togglePast();

  assert.deepEqual(only(log, "web.ui.past.toggled"), { open: true });
});

test("viewSession_rowTapped_logsTheViewWithNoSessionKey", async () => {
  const { controller, log } = setup();

  await controller.viewSession("agent:main:2026-11-30");

  assert.deepEqual(only(log, "web.ui.past.session.viewed"), {});
});

test("requestSkills_refreshTapped_logsTheRequest", () => {
  const { controller, log } = setup();
  log.events.length = 0;

  controller.requestSkills();

  assert.deepEqual(only(log, "web.app.skills.requested"), {});
});

test("setHostVisible_hostBackgrounded_logsTheVisibilityItWasGiven", () => {
  const { controller, log } = setup();

  controller.setHostVisible(false);

  assert.deepEqual(only(log, "web.host.visibility.changed"), { visible: false });
});
