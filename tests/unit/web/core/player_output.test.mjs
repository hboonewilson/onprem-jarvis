// The reusable audio output: unlocked inside a tap, so replies that arrive
// later may play (iOS refuses `play()` on an element created outside a tap).

import assert from "node:assert/strict";
import { test } from "node:test";

import { VOICE_RATE } from "../../../../web/core/player.js";
import { playerRig as streamingSetup } from "../helpers.mjs";

// Retain explicit coverage of the legacy immediate-playback comparison mode.
const setup = (options = {}) => streamingSetup({ ...options, bufferUntilComplete: false });

/** A one-segment reply, as the bridge sends it: the segment, then the end frame. */
const reply = (player, turn = "t-1") => {
  player.beginTurn(turn);
  player.accept({ turn, seq: 0, final: false, segment: 0, segment_final: true }, new Uint8Array([1]));
  player.accept({ turn, seq: 1, final: true }, new Uint8Array());
};
const settle = () => new Promise((resolve) => setImmediate(resolve));
const refusal = () => Object.assign(new Error("autoplay"), { name: "NotAllowedError" });

test("unlock_startsOneElementOnSilence", () => {
  const { player, audios } = setup();

  player.unlock();
  player.unlock();

  assert.equal(audios.length, 1);
  assert.match(audios[0].src, /^data:audio\/wav;base64,/);
  assert.equal(audios[0].paused, false);
});

test("unlock_afterAPlaySucceeded_doesNothing", async () => {
  const { player, audios } = setup();
  player.unlock();
  await settle();

  player.unlock();

  assert.equal(audios[0].plays, 1);
});

test("unlock_fallbackElementNeverPlayed_isUnlockedOnTheNextTap", async () => {
  const { player, audios } = setup({ playResult: Promise.reject(refusal()) });
  reply(player);
  await settle();
  player.stop();
  audios[0].playResult = Promise.resolve();

  player.unlock();

  assert.match(audios[0].src, /^data:audio\/wav;/);
  assert.equal(audios[0].plays, 2);
});

test("unlock_whileARefusedReplyWaits_leavesItForReplay", async () => {
  const { player, audios } = setup({ playResult: Promise.reject(refusal()) });
  reply(player);
  await settle();

  player.unlock();

  assert.equal(audios[0].src, "blob:1");
});

test("unlock_thenReply_playsThroughTheUnlockedElement", () => {
  const { player, audios } = setup();
  player.unlock();

  reply(player);

  assert.equal(audios.length, 1);
  assert.equal(audios[0].src, "blob:1");
  assert.equal(audios[0].plays, 2);
});

test("unlock_volumeZero_replyStillStartsMuted", () => {
  const { player, audios } = setup();
  player.setVolume(0);
  player.unlock();

  reply(player);

  assert.equal(audios[0].muted, true);
});

test("unlock_refused_isLoggedAndRetriedOnTheNextTap", async () => {
  const { player, audios, log } = setup({ playResult: Promise.reject(refusal()) });

  player.unlock();
  await settle();
  player.unlock();

  assert.equal(log.named("web.player.unlock.failed")[0].fields.error, "NotAllowedError");
  assert.equal(audios.length, 1);
  assert.equal(audios[0].plays, 2);
});

test("unlock_succeeded_isLogged", async () => {
  const { player, log } = setup();

  player.unlock();
  await settle();

  assert.equal(log.named("web.player.unlock.succeeded").length, 1);
});

test("replay_afterRefusal_playsTheReplyAgainFromItsFirstSegment", async () => {
  const { player, audios, blobs } = setup({ playResult: Promise.reject(refusal()) });
  reply(player);
  await settle();
  audios[0].playResult = Promise.resolve();

  const replayed = player.replay();

  assert.equal(replayed, true);
  assert.equal(audios.length, 1);
  assert.equal(audios[0].plays, 2);
  assert.equal(audios[0].src, "blob:2");
  assert.equal(blobs[1], blobs[0], "the same segment, loaded again");
});

test("replay_nothingReceived_returnsFalse", () => {
  const { player } = setup();

  assert.equal(player.replay(), false);
});

test("replay_refusedAgain_reportsTheError", async () => {
  const { player, errors } = setup({ playResult: Promise.reject(refusal()) });
  reply(player);
  await settle();

  player.replay();
  await settle();

  assert.equal(errors.length, 2);
});

test("ended_fromAnEarlierReply_keepsTheNewerOne", () => {
  const { player, audios, revoked } = setup();
  player.unlock();
  reply(player, "t-1");
  const endedFirst = audios[0].onended;
  reply(player, "t-2");

  endedFirst();

  assert.deepEqual(revoked, ["blob:1"]);
});

test("newTurn_pausesTheUnlockedElementButKeepsIt", () => {
  const { player, audios } = setup();
  player.unlock();
  reply(player, "t-1");

  reply(player, "t-2");

  assert.equal(audios.length, 1);
  assert.equal(audios[0].src, "blob:2");
});

test("reply_playsAtTheVoiceRateWithPitchKept", () => {
  const { player, audios } = setup();
  player.unlock();

  reply(player);

  assert.equal(audios[0].playbackRate, VOICE_RATE);
  // A new src resets playbackRate to the default, so the default must match too.
  assert.equal(audios[0].defaultPlaybackRate, VOICE_RATE);
  assert.equal(audios[0].preservesPitch, true);
});

test("voiceRate_isOneAndAQuarter", () => {
  assert.equal(VOICE_RATE, 1.25);
});
