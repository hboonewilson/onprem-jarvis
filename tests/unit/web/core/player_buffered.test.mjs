import assert from "node:assert/strict";
import { test } from "node:test";
import { playerRig } from "../helpers.mjs";

const bytes = (...values) => new Uint8Array(values);
const part = (seq, segment, last = true, turn = "t-1") => ({ turn, seq, final: false, segment, segment_final: last });
const end = (seq, turn = "t-1") => ({ turn, seq, final: true });
// Undefined exercises the production constructor default, not a fixture override.
const setup = (options = {}) => playerRig({ ...options, bufferUntilComplete: undefined });

test("buffered_default_doesNotPlayOrCaptionUntilWholeReplyArrives", () => {
  const captions = [];
  const { player, audios, speaking, log } = setup({ onSegment: (i) => captions.push(i) });
  player.beginTurn("t-1");
  player.accept(part(0, 0), bytes(1));
  player.accept(part(1, 1), bytes(2));
  assert.equal(audios.length, 0);
  assert.deepEqual(captions, []);
  assert.deepEqual(speaking, []);
  assert.equal(log.named("web.player.playback.started").length, 0);
  player.accept(end(2), bytes());
  assert.equal(audios[0].plays, 1);
  assert.deepEqual(captions, [0]);
  assert.deepEqual(speaking, [true]);
  assert.equal(log.named("web.player.playback.started").length, 1);
});

test("buffered_outOfOrderFinal_waitsForAllContiguousChunks", () => {
  const { player, audios, blobs } = setup();
  player.beginTurn("t-1");
  player.accept(end(2), bytes());
  player.accept(part(1, 0), bytes(2));
  assert.equal(audios.length, 0);
  player.accept(part(0, 0, false), bytes(1));
  assert.equal(audios[0].plays, 1);
  assert.equal(blobs[0].size, 2);
});

test("buffered_queuedSegments_drainWithoutSupplyWaits", () => {
  const { player, audios, log, speaking } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0), bytes(1));
  player.accept(part(1, 1), bytes(2));
  player.accept(end(2), bytes());
  audios[0].onended();
  assert.equal(audios[0].plays, 2);
  audios[0].onended();
  assert.equal(log.named("web.player.segment.waited").length, 0);
  assert.deepEqual(speaking, [true, false]);
});

test("buffered_replayCannotBypassBufferingButWorksAfterCompletion", () => {
  const { player, audios } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0), bytes(1));
  assert.equal(player.replay(), false);
  assert.equal(audios.length, 0);
  player.accept(end(1), bytes());
  audios[0].ended();
  assert.equal(player.replay(), true);
  // A fresh element: the one that played the reply was given back to iOS
  // when the reply finished, so the next recording can have the mic.
  assert.equal(audios[1].plays, 1);
});

test("buffered_partialFailureEnd_playsTheAudioAlreadyReceived", () => {
  const { player, audios } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0), bytes(1));
  assert.equal(audios.length, 0);
  // Bridge closes partial audio before delivering tts_failed.
  player.accept(end(1), bytes());
  assert.equal(audios[0].plays, 1);
});

test("buffered_newTurn_discardsWaitingAudioAndItsStaleFinal", () => {
  const { player, audios } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0), bytes(1));
  player.beginTurn("t-2");
  player.accept(end(1), bytes());
  assert.equal(audios.length, 0);
  player.accept(part(0, 0, true, "t-2"), bytes(2));
  player.accept(end(1, "t-2"), bytes());
  assert.equal(audios[0].plays, 1);
});

test("buffered_muteAndUnlock_surviveWaitingForFinal", () => {
  const { player, audios } = setup();
  player.unlock();
  player.setVolume(0);
  player.beginTurn("t-1");
  player.accept(part(0, 0), bytes(1));
  assert.equal(audios[0].plays, 1, "only tap-unlock silence has played");
  player.accept(end(1), bytes());
  assert.equal(audios.length, 1);
  assert.equal(audios[0].plays, 2);
  assert.equal(audios[0].muted, true);
  assert.equal(audios[0].playbackRate, 1.25);
});

test("buffered_latePlayRejectionFromStoppedReply_cannotRaiseANewTurnError", async () => {
  let reject;
  const pending = new Promise((resolve, rejectPlay) => { reject = rejectPlay; });
  const { player, errors } = setup({ playResult: pending });
  player.beginTurn("t-1");
  player.accept(part(0, 0), bytes(1));
  player.accept(end(1), bytes());
  player.beginTurn("t-2");
  reject(Object.assign(new Error("old playback"), { name: "NotAllowedError" }));
  await Promise.resolve();
  assert.deepEqual(errors, []);
  assert.equal(player.turn, "t-2");
});

test("buffered_autoplayRefusal_isReportedAfterCompletionAndRetainsReplay", async () => {
  const error = Object.assign(new Error("autoplay"), { name: "NotAllowedError" });
  const { player, errors, audios } = setup({ playResult: Promise.reject(error) });
  player.beginTurn("t-1");
  player.accept(part(0, 0), bytes(1));
  player.accept(end(1), bytes());
  await Promise.resolve();
  assert.deepEqual(errors, [error]);
  audios[0].playResult = Promise.resolve();
  assert.equal(player.replay(), true);
  await Promise.resolve();
  assert.equal(player.speaking, true);
});

test("buffered_emptyCompletedReply_finishesWithoutCreatingAudio", () => {
  const { player, audios, log } = setup();
  player.beginTurn("t-1");
  player.accept(end(0), bytes());
  assert.equal(audios.length, 0);
  assert.equal(player.speaking, false);
  assert.equal(log.named("web.player.reply.finished").length, 1);
});

// The iPhone gives an app one audio session, and the element that played the
// reply holds it. The next recording then captures 1-2 chunks and stops,
// while the microphone track still reports itself live. Bridge log,
// 2026-11-17/18: 8 of the 11 recordings that followed a played reply failed,
// and the recording after a reconnect — which destroys the element — was
// good 6 times out of 6 (docs/tech-debt.md).
test("buffered_replyFinished_releasesTheAudioElementSoTheMicrophoneCanHaveIt", async () => {
  const { player, audios, log } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0), bytes(1));
  player.accept(end(1), bytes());
  await Promise.resolve();

  audios[0].ended();

  assert.equal(audios[0].paused, true);
  assert.equal(audios[0].src, "", "the source is cleared, not merely paused");
  assert.equal(audios[0].loads, 1, "load() lets the element go");
  assert.equal(log.named("web.player.audio.released").length, 1);
});

test("buffered_nextReply_buildsAFreshElement", async () => {
  const { player, audios } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0), bytes(1));
  player.accept(end(1), bytes());
  audios[0].ended();

  player.beginTurn("t-2");
  player.accept(part(0, 0, true, "t-2"), bytes(2));
  player.accept(end(1, "t-2"), bytes());

  assert.equal(audios.length, 2, "the released element is not reused");
  assert.equal(audios[1].plays, 1);
});

test("buffered_replayAfterRelease_playsTheReplyAgain", () => {
  const { player, audios } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0), bytes(1));
  player.accept(end(1), bytes());
  audios[0].ended();

  assert.equal(player.replay(), true);

  assert.equal(audios.length, 2);
  assert.equal(audios[1].plays, 1);
});
