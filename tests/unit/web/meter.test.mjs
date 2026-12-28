// The waveform: bars driven by real levels, the mic's while listening and the
// reply's while speaking (docs/plans/completed/plan-ui-overhaul.md, slice 3).

import assert from "node:assert/strict";
import { test } from "node:test";

import { FPS, Meter, barScales, envelope, rmsLevel } from "../../../web/meter.js";
import { recordingLog } from "./helpers.mjs";

const near = (actual, expected) => assert.ok(Math.abs(actual - expected) < 1e-6, `${actual} ≉ ${expected}`);

test("envelope_isOneLevelPerFrameScaledToTheLoudest", () => {
  const rate = FPS * 4; // four samples per frame
  const samples = new Float32Array([0, 0, 0, 0, 0.5, -0.5, 0.5, -0.5, 0.25, -0.25, 0.25, -0.25]);

  const levels = envelope(samples, rate);

  assert.equal(levels.length, 3);
  near(levels[0], 0);
  near(levels[1], 1);
  near(levels[2], 0.5);
});

test("envelope_silence_isAllZeroNotNaN", () => {
  assert.deepEqual(envelope(new Float32Array(8), FPS * 4), [0, 0]);
});

test("rmsLevel_centredBytesAreSilence", () => {
  assert.equal(rmsLevel(new Uint8Array([128, 128, 128, 128])), 0);
});

test("rmsLevel_loudSignal_isCappedAtOne", () => {
  assert.equal(rmsLevel(new Uint8Array([0, 255, 0, 255])), 1);
});

test("barScales_newestLevelInTheMiddleSpreadingOutward", () => {
  const scales = barScales([1, 0.5, 0], [1, 1, 1, 1, 1]);

  assert.deepEqual(scales, [0.06, 0.5, 1, 0.5, 0.06]);
});

test("barScales_followEachBarsShape", () => {
  assert.deepEqual(barScales([1], [0.5, 1]), [0.5, 1]);
});

/** A meter wired to fakes: frames run when the test says, bars are plain objects. */
function rig({ decode, context } = {}) {
  const frames = [];
  const root = { dataset: {} };
  const bars = [0.5, 1, 0.5].map((h) => ({ style: { transform: "", getPropertyValue: () => String(h) } }));
  const analyser = { fftSize: 0, getByteTimeDomainData: (bytes) => bytes.fill(255, 0, bytes.length / 2) };
  const fakeContext = context !== undefined ? context : {
    state: "suspended",
    resume() {
      this.state = "running";
      return Promise.resolve();
    },
    createAnalyser: () => analyser,
    createMediaStreamSource: () => ({ connect() {}, disconnect() {} }),
  };
  const log = recordingLog();
  const meter = new Meter({
    root,
    bars,
    createContext: () => fakeContext,
    decode: decode ?? (async () => ({ getChannelData: () => new Float32Array(FPS * 2).fill(0.5), sampleRate: FPS * 2 })),
    requestFrame: (fn) => frames.push(fn),
    cancelFrame: () => frames.splice(0),
    log,
  });
  const runFrame = () => frames.splice(0).forEach((fn) => fn());
  return { meter, root, bars, frames, runFrame, log, context: fakeContext };
}

test("meter_unlock_resumesTheAudioContextInsideTheTap", () => {
  const { meter, context } = rig();

  meter.unlock();

  assert.equal(context.state, "running");
});

test("meter_listening_drivesTheBarsFromTheMicAndMarksTheMeterOn", () => {
  const { meter, root, bars, runFrame } = rig();
  meter.unlock();

  meter.listen({});
  runFrame();

  assert.equal(root.dataset.meter, "on");
  assert.match(bars[1].style.transform, /^scaleY\(/);
  assert.notEqual(bars[1].style.transform, "scaleY(0.06)");
});

test("meter_stop_clearsTheMeterSoTheDecorativeAnimationReturns", () => {
  const { meter, root, frames, runFrame } = rig();
  meter.unlock();
  meter.listen({});
  runFrame();

  meter.stop();

  assert.equal(root.dataset.meter, "off");
  assert.equal(frames.length, 0);
});

test("meter_speaking_followsTheSegmentsLoudnessAtThePlaybackPosition", async () => {
  const { meter, root, bars, runFrame } = rig();
  const audio = { currentTime: 0.5 };

  await meter.speak(new Blob(["x"]), audio);
  runFrame();

  assert.equal(root.dataset.meter, "on");
  assert.equal(bars[1].style.transform, "scaleY(1)");
});

test("meter_speakingWhenDecodingFails_staysDecorativeAndWarnsOnce", async () => {
  const { meter, root, log } = rig({ decode: async () => Promise.reject(Object.assign(new Error("no"), { name: "EncodingError" })) });

  await meter.speak(new Blob(["x"]), { currentTime: 0 });
  await meter.speak(new Blob(["x"]), { currentTime: 0 });

  assert.notEqual(root.dataset.meter, "on");
  assert.equal(log.named("web.meter.decode.failed").length, 1);
});

test("meter_listeningWithoutAContextStarted_staysDecorative", () => {
  const { meter, root } = rig();

  meter.listen({});

  assert.notEqual(root.dataset.meter, "on");
});

test("meter_noWebAudio_staysDecorativeWithoutThrowing", () => {
  const { meter, root } = rig({ context: null });

  meter.unlock();
  meter.listen({});

  assert.notEqual(root.dataset.meter, "on");
});

test("meter_stopAfterListening_suspendsTheContextSoTheReplyIsNotHeldInTheEarpiece", () => {
  const { meter, context } = rig();
  context.suspend = function () {
    this.state = "suspended";
    return Promise.resolve();
  };
  meter.unlock();
  meter.listen({});

  meter.stop();

  assert.equal(context.state, "suspended");
});
