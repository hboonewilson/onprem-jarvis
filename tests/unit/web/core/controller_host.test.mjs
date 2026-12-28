// Controller: the host app going to the background. A plug-in cannot reload
// its host on return as the web page does, so the core stops the reply and
// leaves it for the reply card.

import assert from "node:assert/strict";
import { test } from "node:test";

import { appRig as setup } from "./controller_rig.mjs";

const chunk = (turn, seq) => ({ turn, seq, final: false, segment: 0 });
const accepted = (player) => player.calls.filter(([call]) => call === "accept").map(([, seq]) => seq);

test("setHostVisible_hiddenWhileSpeaking_stopsThePlayer", () => {
  const { controller, player } = setup();
  controller.sendText("hi");
  controller.onSpeaking(true);

  controller.setHostVisible(false);

  assert.deepEqual(player.calls.at(-1), ["stop"]);
  assert.equal(controller.state.hostHidden, true);
  assert.equal(controller.state.heardTurn, null);
});

test("setHostVisible_hiddenWhileIdle_leavesThePlayerAlone", () => {
  const { controller, player } = setup();

  controller.setHostVisible(false);

  assert.equal(player.calls.some(([call]) => call === "stop"), false);
});

test("onAudio_whileHidden_isDroppedForTheRestOfThatTurn", () => {
  const { controller, player, log } = setup();
  controller.sendText("hi");
  controller.onAudio(chunk("t-1", 0), new Uint8Array());

  controller.setHostVisible(false);
  controller.onAudio(chunk("t-1", 1), new Uint8Array());
  controller.setHostVisible(true);
  controller.onAudio(chunk("t-1", 2), new Uint8Array());

  assert.deepEqual(accepted(player), [0]);
  assert.equal(log.events.filter((e) => e.event === "web.app.reply.held").length, 1);
});

test("onAudio_nextTurnAfterReturning_plays", () => {
  const { controller, player } = setup();
  controller.sendText("first");
  controller.setHostVisible(false);
  controller.onAudio(chunk("t-1", 0), new Uint8Array());
  controller.setHostVisible(true);
  controller.onServerMessage({ type: "reply.final", turn: "t-1", seq: 1, payload: { text: "Done." } });

  controller.sendText("second");
  controller.onAudio(chunk("t-2", 0), new Uint8Array());

  assert.deepEqual(accepted(player), [0]);
  assert.equal(player.turn, "t-2");
});

test("playLastReply_afterAHeldReply_playsTheReplayedAudio", () => {
  const { controller, player, transport } = setup();
  controller.sendText("hi");
  controller.setHostVisible(false);
  controller.onAudio(chunk("t-1", 0), new Uint8Array());
  controller.setHostVisible(true);
  controller.onServerMessage({ type: "reply.segment", turn: "t-1", seq: 2, payload: { segment: 0, text: "Done." } });
  controller.onServerMessage({ type: "status", turn: "t-1", seq: 3, payload: { phase: "idle", label: "" } });
  assert.equal(controller.state.turn, null);

  controller.playLastReply();
  controller.onAudio(chunk("t-1", 0), new Uint8Array());

  assert.equal(transport.sent.at(-1).type, "reply.replay");
  assert.deepEqual(accepted(player), [0]);
});
