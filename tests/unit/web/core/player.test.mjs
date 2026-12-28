import assert from "node:assert/strict";
import { test } from "node:test";

import { SegmentAssembler, volumeIsSettable } from "../../../../web/core/player.js";
import { playerRig as streamingSetup } from "../helpers.mjs";

// Retain explicit coverage of the legacy immediate-playback comparison mode.
const setup = (options = {}) => streamingSetup({ ...options, bufferUntilComplete: false });

const bytes = (...values) => new Uint8Array(values);
/** A chunk of reply segment `segment`; `last` marks the segment's final chunk. */
const part = (seq, segment, last = false, turn = "t-1") => ({ turn, seq, final: false, segment, segment_final: last });
/** The turn's end: no more segments are coming. */
const end = (seq, turn = "t-1") => ({ turn, seq, final: true });
const contents = async (blob) => [...new Uint8Array(await blob.arrayBuffer())];

test("assembler_segmentChunksInOrder_releaseTheSegmentAtItsLastChunk", () => {
  const assembler = new SegmentAssembler();

  assembler.push(part(0, 0), bytes(1));
  assert.deepEqual(assembler.takeReady(), []);
  assembler.push(part(1, 0, true), bytes(2));

  assert.deepEqual(assembler.takeReady(), [[bytes(1), bytes(2)]]);
});

test("assembler_reorderedChunks_releaseSegmentsInSeqOrder", () => {
  const assembler = new SegmentAssembler();

  assembler.push(part(2, 1, true), bytes(30));
  assembler.push(part(1, 0, true), bytes(20));
  assert.deepEqual(assembler.takeReady(), []);
  assembler.push(part(0, 0), bytes(10));

  assert.deepEqual(assembler.takeReady(), [[bytes(10), bytes(20)], [bytes(30)]]);
});

test("assembler_endFrame_marksTheReplyEndedOnceEverythingBeforeIsIn", () => {
  const assembler = new SegmentAssembler();
  assembler.push(end(1), bytes());
  assembler.takeReady();
  assert.equal(assembler.ended, false);

  assembler.push(part(0, 0, true), bytes(1));
  assembler.takeReady();

  assert.equal(assembler.ended, true);
});

test("assembler_duplicateSeq_isReportedAndFirstCopyKept", () => {
  const assembler = new SegmentAssembler();
  assembler.push(part(0, 0), bytes(1));

  assert.equal(assembler.push(part(0, 0, true), bytes(9)), "duplicate");
  assembler.push(part(1, 0, true), bytes(2));
  assert.deepEqual(assembler.takeReady(), [[bytes(1), bytes(2)]]);
});

test("assembler_seqAlreadyReleased_isADuplicate", () => {
  const assembler = new SegmentAssembler();
  assembler.push(part(0, 0, true), bytes(1));
  assembler.takeReady();

  assert.equal(assembler.push(part(0, 0, true), bytes(1)), "duplicate");
});

test("assembler_seqBeyondTheEnd_isRejected", () => {
  const assembler = new SegmentAssembler();
  assembler.push(end(1), bytes());

  assert.equal(assembler.push(part(5, 3, true), bytes(5)), "beyond_final");
  assert.equal(assembler.push(end(2), bytes()), "beyond_final");
});

test("player_firstSegment_playsBeforeTheRestArrive", async () => {
  const { player, audios, blobs } = setup();
  player.beginTurn("t-1");

  player.accept(part(0, 0, true), bytes(1, 2));

  assert.equal(audios.length, 1);
  assert.equal(audios[0].paused, false);
  assert.deepEqual(await contents(blobs[0]), [1, 2]);
  assert.equal(blobs[0].type, "audio/ogg");
});

test("player_segmentArrivingWhilePlaying_waitsForTheEndOfTheCurrentOne", () => {
  const { player, audios, blobs } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0, true), bytes(1));

  player.accept(part(1, 1, true), bytes(2));

  assert.equal(blobs.length, 1, "the second segment is not loaded yet");
  audios[0].onended();
  assert.equal(audios[0].src, "blob:2");
  assert.equal(audios[0].plays, 2);
});

test("player_segmentEnded_revokesItsUrl", () => {
  const { player, audios, revoked } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0, true), bytes(1));
  player.accept(part(1, 1, true), bytes(2));

  audios[0].onended();

  assert.deepEqual(revoked, ["blob:1"]);
});

test("player_incompleteSegment_doesNotPlay", () => {
  const { player, audios } = setup();
  player.beginTurn("t-1");

  player.accept(part(1, 0, true), bytes(2));

  assert.equal(audios.length, 0);
});

test("player_gapBetweenSegments_isLoggedWithItsLength", () => {
  let clock = 1000;
  const { player, audios, log } = setup({ now: () => clock });
  player.beginTurn("t-1");
  player.accept(part(0, 0, true), bytes(1));
  audios[0].onended();

  clock = 1800;
  player.accept(part(1, 1, true), bytes(2));

  const [waited] = log.named("web.player.segment.waited");
  assert.deepEqual(waited.fields, { turn: "t-1", segment: 1, ms: 800 });
});

test("player_lastSegmentEnded_logsTheReplyFinishedWithoutAGap", () => {
  const { player, audios, log } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0, true), bytes(1));
  player.accept(end(1), bytes());

  audios[0].onended();

  assert.equal(log.named("web.player.reply.finished")[0].fields.segments, 1);
  assert.equal(log.named("web.player.segment.waited").length, 0);
});

test("player_playbackStarted_isLoggedOnceWithTheFirstSegmentsSize", () => {
  const { player, audios, log } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0), bytes(1));
  player.accept(part(1, 0, true), bytes(2, 3));
  player.accept(part(2, 1, true), bytes(4));
  audios[0].onended();

  const started = log.named("web.player.playback.started");
  assert.equal(started.length, 1);
  assert.deepEqual(started[0].fields, { turn: "t-1", chunks: 2, bytes: 3 });
});

test("player_chunkForAnotherTurn_isIgnoredAndLogged", () => {
  const { player, audios, log } = setup();
  player.beginTurn("t-2");

  player.accept(part(0, 0, true, "t-1"), bytes(1));

  assert.equal(audios.length, 0);
  assert.equal(log.named("web.player.chunk.stale").length, 1);
});

test("player_duplicateChunk_isLoggedAsWarning", () => {
  const { player, log } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0), bytes(1));

  player.accept(part(0, 0), bytes(1));

  assert.equal(log.named("web.player.chunk.rejected")[0].fields.outcome, "duplicate");
});

test("player_volumeBeforePlayback_appliesToEverySegment", () => {
  const { player, audios } = setup();
  player.setVolume(40);
  player.beginTurn("t-1");
  player.accept(part(0, 0, true), bytes(1));
  player.accept(part(1, 1, true), bytes(2));

  audios[0].onended();

  assert.equal(audios[0].volume, 0.4);
  assert.equal(audios[0].muted, false);
});

test("player_volumeZero_mutesTheAudio", () => {
  const { player, audios } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0, true), bytes(1));

  player.setVolume(0);

  assert.equal(audios[0].muted, true);
});

test("player_volumeDuringPlayback_changesTheCurrentAudio", () => {
  const { player, audios } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0, true), bytes(1));

  player.setVolume(70);

  assert.equal(audios[0].volume, 0.7);
});

test("player_speaking_isReportedWhenTheFirstSegmentStartsAndWhenTheReplyEnds", () => {
  const { player, audios, speaking } = setup();
  player.beginTurn("t-1");

  player.accept(part(0, 0, true), bytes(1));
  player.accept(part(1, 1, true), bytes(2));
  audios[0].onended();
  player.accept(end(2), bytes());
  audios[0].onended();

  assert.deepEqual(speaking, [true, false]);
});

test("player_speaking_staysOnThroughAGapBetweenSegments", () => {
  const { player, audios, speaking } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0, true), bytes(1));

  audios[0].onended();

  assert.deepEqual(speaking, [true]);
});

test("player_stopWhileSpeaking_reportsSilence", () => {
  const { player, speaking } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0, true), bytes(1));

  player.stop();
  player.stop();

  assert.deepEqual(speaking, [true, false]);
});

test("player_playRefused_reportsSilence", async () => {
  const refusal = Object.assign(new Error("autoplay"), { name: "NotAllowedError" });
  const { player, speaking } = setup({ playResult: Promise.reject(refusal) });
  player.beginTurn("t-1");

  player.accept(part(0, 0, true), bytes(1));
  await new Promise((resolve) => setImmediate(resolve));

  assert.deepEqual(speaking, [true, false]);
});

test("player_eachSegment_isReportedAsItStarts", () => {
  const segments = [];
  const { player, audios } = setup({ onSegment: (index) => segments.push(index) });
  player.beginTurn("t-1");
  player.accept(part(0, 0, true), bytes(1));
  player.accept(part(1, 1, true), bytes(2));

  audios[0].onended();

  assert.deepEqual(segments, [0, 1]);
});

test("volumeIsSettable_trueWhereTheElementKeepsTheVolume", () => {
  assert.equal(volumeIsSettable({ volume: 1 }), true);
});

test("volumeIsSettable_falseWhereTheElementIgnoresIt", () => {
  const ios = { get volume() { return 1; }, set volume(_) {} };

  assert.equal(volumeIsSettable(ios), false);
});

test("player_newTurn_stopsPreviousAudioAndDropsItsQueue", () => {
  const { player, audios, revoked } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0, true), bytes(1));
  player.accept(part(1, 1, true), bytes(2));

  player.beginTurn("t-2");
  audios[0].onended();

  assert.equal(audios[0].paused, true);
  assert.deepEqual(revoked, ["blob:1"]);
  assert.equal(audios[0].src, "blob:1", "the old turn's second segment never loads");
});

test("player_stop_discardsPartialChunks", () => {
  const { player, audios } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0), bytes(1));

  player.stop();
  player.accept(part(1, 0, true), bytes(2));

  assert.equal(audios.length, 0);
});

test("player_playRejected_logsErrorAndReportsIt", async () => {
  const refusal = Object.assign(new Error("autoplay"), { name: "NotAllowedError" });
  const { player, errors, log } = setup({ playResult: Promise.reject(refusal) });
  player.beginTurn("t-1");

  player.accept(part(0, 0, true), bytes(1));
  await new Promise((resolve) => setImmediate(resolve));

  assert.equal(log.named("web.player.playback.failed")[0].fields.error, "NotAllowedError");
  assert.equal(errors[0], refusal);
});

test("player_endArrivingAfterTheLastSegmentEnded_finishesTheReply", () => {
  const { player, audios, log } = setup();
  player.beginTurn("t-1");
  player.accept(part(0, 0, true), bytes(1));
  audios[0].onended();

  player.accept(end(1), bytes());

  assert.equal(log.named("web.player.reply.finished").length, 1);
  assert.equal(log.named("web.player.segment.waited").length, 0);
});
