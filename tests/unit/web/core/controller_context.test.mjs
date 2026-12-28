// Controller: the context tray. Skills are asked for on connecting, picked
// into the tray, and go with the next turn (docs/plans/completed/plan-context-tray.md).

import assert from "node:assert/strict";
import { test } from "node:test";

import { appRig as setup } from "./controller_rig.mjs";

const SKILLS = [{ name: "weather", description: "Forecasts." }];
const listed = (controller) =>
  controller.onServerMessage({ type: "skills", turn: null, seq: null, payload: { skills: SKILLS } });
const sentOf = (transport, type) => transport.sent.filter((m) => m.type === type);

test("connecting_asksForTheSkills", () => {
  const { controller, transport } = setup();

  controller.onServerMessage({ type: "hello.ack", turn: null, seq: null, payload: { ready: true } });

  assert.equal(sentOf(transport, "skills.list").length, 1);
  assert.equal(controller.state.skills.status, "loading");
});

test("helloAckNotReady_doesNotAskYet", () => {
  const { controller, transport } = setup();

  controller.onServerMessage({ type: "hello.ack", turn: null, seq: null, payload: { ready: false } });

  assert.equal(sentOf(transport, "skills.list").length, 0);
});

test("requestSkills_whenOffline_staysAsItWas", () => {
  const { controller, transport } = setup();
  listed(controller);
  transport.open = false;

  controller.requestSkills();

  assert.equal(controller.state.skills.status, "ready");
});

test("voiceTurn_carriesTheTrayAndEmptiesIt", async () => {
  const { controller, transport } = setup();
  listed(controller);
  controller.toggleSkill("weather");

  await controller.tapMain();

  assert.deepEqual(sentOf(transport, "turn.begin")[0].payload, { mode: "voice", context: { skills: ["weather"] } });
  assert.deepEqual(controller.state.tray, []);
});

test("textTurn_carriesTheTray", () => {
  const { controller, transport } = setup();
  listed(controller);
  controller.toggleSkill("weather");

  controller.sendText("rain?");

  assert.deepEqual(sentOf(transport, "turn.begin")[0].payload, { mode: "text", text: "rain?", context: { skills: ["weather"] } });
  assert.deepEqual(controller.state.entries.at(-1).skills, ["weather"]);
});

test("turnWithAnEmptyTray_sendsNoContext", () => {
  const { controller, transport } = setup();

  controller.sendText("hi");

  assert.equal(sentOf(transport, "turn.begin")[0].payload.context, undefined, "dropped from the frame");
});

test("turnThatCouldNotBeSent_keepsTheTray", async () => {
  const { controller, transport } = setup();
  listed(controller);
  controller.toggleSkill("weather");
  transport.open = false;

  controller.sendText("rain?");
  await new Promise((resolve) => setImmediate(resolve));

  assert.deepEqual(controller.state.tray, ["weather"]);
});

test("trayControls_removeClearAndSidebar", () => {
  const { controller } = setup();
  listed(controller);
  controller.toggleSkill("weather");

  controller.removeSkill("weather");
  controller.toggleSkill("weather");
  controller.clearTray();
  controller.toggleSidebar();
  controller.toggleSidebarSheet();
  controller.filterContext("wea");

  const { tray, sidebarHidden, sidebarOpen, query } = controller.state;
  assert.deepEqual([tray, sidebarHidden, sidebarOpen, query], [[], true, true, "wea"]);
});

test("turnStarted_logsHowManySkillsWentNotWhich", () => {
  const { controller, log } = setup();
  listed(controller);
  controller.toggleSkill("weather");

  controller.sendText("rain?");

  assert.equal(log.named("web.app.turn.started").at(-1).fields.skills, 1);
});
