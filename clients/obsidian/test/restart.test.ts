// When the panel restarts its audio after a stalled recording.
//
// Seen in the bridge log on 2026-11-17 at 19:17: three stalls in a row,
// 17 s and 33 s apart, with no reconnect between them — and the recording
// right after the next reconnect was fine. The view compared the error by
// object identity against `MIC_STALLED`, which is one shared constant, so it
// restarted once in a panel's whole life and never again.
import assert from "node:assert/strict";
import { test } from "node:test";

import { RestartGate } from "../src/restart.ts";

const STALLED = { code: "mic_stalled" };

test("a stalled recording asks for a restart", () => {
  assert.equal(new RestartGate().needed(STALLED), true);
});

test("the same stall drawn again does not restart twice", () => {
  const gate = new RestartGate();
  gate.needed(STALLED);

  assert.equal(gate.needed(STALLED), false);
});

test("a second stall after the error cleared restarts again", () => {
  const gate = new RestartGate();
  gate.needed(STALLED);
  gate.needed(null); // the next turn starts; the error goes

  assert.equal(gate.needed(STALLED), true, "the same shared error object is a new stall");
});

test("another kind of error does not restart the audio", () => {
  assert.equal(new RestartGate().needed({ code: "send_failed" }), false);
});

test("an unrelated error between two stalls does not block the second", () => {
  const gate = new RestartGate();
  gate.needed(STALLED);
  gate.needed({ code: "send_failed" });

  assert.equal(gate.needed(STALLED), true);
});
