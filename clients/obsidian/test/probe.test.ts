// The feasibility probe: what it reports for a host with and without voice.
// Run with `npm test`, which bundles it with esbuild first.
import assert from "node:assert/strict";
import { test } from "node:test";

import { describeProbe, probe, probeFields } from "../src/probe.ts";

function fakeWindow({ recorderTypes = [] as string[], oggOpus = "", mic = true, recorder = true } = {}) {
  const MediaRecorder = Object.assign(function MediaRecorder() {}, {
    isTypeSupported: (type: string) => recorderTypes.includes(type),
  });
  return {
    location: { origin: "capacitor://localhost" },
    navigator: { mediaDevices: mic ? { getUserMedia: () => undefined } : undefined },
    MediaRecorder: recorder ? MediaRecorder : undefined,
    document: { createElement: () => ({ canPlayType: () => oggOpus }) },
  } as unknown as Window & typeof globalThis;
}

test("an iPhone-like host records mp4 and plays Ogg/Opus", () => {
  const found = probe(fakeWindow({ recorderTypes: ["audio/mp4"], oggOpus: "maybe" }));

  assert.deepEqual(describeProbe(found), [
    "Origin: capacitor://localhost",
    "Mic API: yes",
    "Recorder claims: audio/mp4",
    "Ogg/Opus playback: maybe",
  ]);
});

test("a host with no mic or recorder says so plainly", () => {
  const found = probe(fakeWindow({ mic: false, recorder: false }));

  assert.deepEqual(describeProbe(found).slice(1), ["Mic API: no", "Recorder claims: no", "Ogg/Opus playback: no"]);
});

test("a recorder with none of the page's formats is named as such", () => {
  assert.equal(describeProbe(probe(fakeWindow()))[2], "Recorder claims: no supported format");
});

// What the probe says in the bridge log. The panel's lines are for a person
// reading a screenshot; these are for `web.host.device.probed`, so they are
// short enumerated values and carry no origin (client identity belongs in
// the `hello` frame, once per connection).
test("the probe reports the best recorder format and the playback answer", () => {
  const found = probe(fakeWindow({ recorderTypes: ["audio/ogg;codecs=opus", "audio/mp4"], oggOpus: "maybe" }));

  assert.deepEqual(probeFields(found), { mime: "audio/ogg;codecs=opus", state: "maybe", outcome: "ok" });
});

test("a host with no recorder format is not ready for a voice turn", () => {
  assert.deepEqual(probeFields(probe(fakeWindow())), { mime: "none", state: "no", outcome: "unsupported" });
});

test("a host with no mic API is unsupported whatever it can play", () => {
  const found = probe(fakeWindow({ mic: false, recorderTypes: ["audio/mp4"], oggOpus: "probably" }));

  assert.equal(probeFields(found).outcome, "unsupported");
});

test("the probe's fields carry no origin", () => {
  const fields: Record<string, string> = probeFields(probe(fakeWindow()));

  assert.equal(Object.values(fields).join(" ").includes("capacitor"), false);
});
