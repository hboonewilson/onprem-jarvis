import assert from "node:assert/strict";
import { test } from "node:test";

import { Mic, MicError, RELAXED_AUDIO, SILENT_BYTES_PER_S, STALL_WATCH_MS, reportedMime } from "../../../../web/core/mic.js";
import { toClientLog } from "../../../../web/core/diagnostics.js";
import { recordingLog } from "../helpers.mjs";

class FakeTrack {
  stopped = false;
  enabled = true;
  readyState = "live";
  muted = false;
  stop() {
    this.stopped = true;
  }
}

class FakeStream {
  tracks = [new FakeTrack()];
  getTracks() {
    return this.tracks;
  }
}

// Behaves like MediaRecorder: stop() flushes one last dataavailable, then onstop.
class FakeRecorder {
  constructor(stream, mimeType) {
    this.stream = stream;
    this.mimeType = mimeType;
    this.state = "inactive";
  }

  start(timesliceMs) {
    this.timesliceMs = timesliceMs;
    this.state = "recording";
  }

  emit(bytes, type = this.mimeType) {
    this.ondataavailable({ data: new Blob([new Uint8Array(bytes)], { type }) });
  }

  stop() {
    this.state = "inactive";
    this.emit([0xff]);
    this.onstop();
  }
}

/** Stands in for `Level`: records what it was asked to do, reports fixed readings. */
function fakeLevel({ peak = 410, rms = 120 } = {}) {
  return { peak, rms, watched: [], stops: 0, watch(stream) { this.watched.push(stream); }, stop() { this.stops += 1; } };
}

function setup({ mimeType = "audio/webm;codecs=opus", getUserMedia, level = fakeLevel() } = {}) {
  const stream = new FakeStream();
  const clock = { ms: 1000 };
  const recorders = [];
  const log = recordingLog();
  // One timer at a time, fired by hand: the watch re-arms itself, so a real
  // clock would make these tests race.
  const timers = { pending: null, cleared: 0 };
  const mic = new Mic({
    getUserMedia: getUserMedia ?? (async () => stream),
    createRecorder: (s) => {
      const recorder = new FakeRecorder(s, mimeType);
      recorders.push(recorder);
      return recorder;
    },
    log,
    level,
    timesliceMs: 250,
    now: () => clock.ms,
    setTimer: (fn, ms) => {
      timers.pending = { fn, ms };
      return timers;
    },
    clearTimer: () => {
      timers.pending = null;
      timers.cleared += 1;
    },
  });
  const fire = () => {
    const due = timers.pending;
    timers.pending = null;
    due?.fn();
  };
  const chunks = [];
  return { mic, stream, level, clock, recorders, log, chunks, timers, fire, onChunk: (c) => chunks.push(c) };
}

/** A chunk payload of `n` bytes, so a test can set the recording's byte rate. */
function bytes(n) {
  return new Array(n).fill(0x41);
}

test("reportedMime_recorderKnowsType_prefersRecorderType", () => {
  assert.equal(reportedMime("audio/webm;codecs=opus", "audio/webm"), "audio/webm;codecs=opus");
});

test("reportedMime_recorderBlank_fallsBackToBlobType", () => {
  assert.equal(reportedMime("", "audio/mp4"), "audio/mp4");
});

test("reportedMime_bothBlank_isUndefinedRatherThanAGuess", () => {
  assert.equal(reportedMime("", ""), undefined);
});

test("acquire_permissionDenied_throwsMicErrorMicDenied", async () => {
  const denied = Object.assign(new Error("no"), { name: "NotAllowedError" });
  const { mic } = setup({ getUserMedia: async () => Promise.reject(denied) });

  await assert.rejects(mic.acquire(), (error) => error instanceof MicError && error.code === "mic_denied");
});

test("acquire_noDevice_throwsMicErrorMicNotFound", async () => {
  const missing = Object.assign(new Error("no"), { name: "NotFoundError" });
  const { mic } = setup({ getUserMedia: async () => Promise.reject(missing) });

  await assert.rejects(mic.acquire(), (error) => error.code === "mic_not_found");
});

test("acquire_failure_isLoggedWithErrorName", async () => {
  const denied = Object.assign(new Error("no"), { name: "NotAllowedError" });
  const { mic, log } = setup({ getUserMedia: async () => Promise.reject(denied) });

  await assert.rejects(mic.acquire());

  assert.equal(log.named("web.mic.acquire.failed")[0].fields.error, "NotAllowedError");
});

test("acquire_insecureContextWithoutMediaDevices_throwsMicInsecure", async () => {
  const mic = new Mic({ getUserMedia: undefined, createRecorder: () => null, log: recordingLog() });

  await assert.rejects(mic.acquire(), (error) => error.code === "mic_insecure" && /HTTPS/.test(error.message));
});

test("record_beforeAcquire_throws", () => {
  const { mic, onChunk } = setup();

  assert.throws(() => mic.record(onChunk), MicError);
});

test("record_startsRecorderWithTimeslice", async () => {
  const { mic, recorders, onChunk } = setup();
  await mic.acquire();

  mic.record(onChunk);

  assert.equal(recorders[0].state, "recording");
  assert.equal(recorders[0].timesliceMs, 250);
  assert.equal(mic.recording, true);
});

test("record_chunks_getIncreasingSeqAndReportedMime", async () => {
  const { mic, recorders, chunks, onChunk } = setup({ mimeType: "audio/mp4" });
  await mic.acquire();
  mic.record(onChunk);

  recorders[0].emit([1, 2]);
  recorders[0].emit([3]);
  await mic.stop();

  assert.deepEqual(
    chunks.map((c) => [c.seq, c.final, c.mime]),
    [
      [0, false, "audio/mp4"],
      [1, false, "audio/mp4"],
      [2, false, "audio/mp4"],
      [3, true, "audio/mp4"],
    ],
  );
  assert.deepEqual([...chunks[0].bytes], [1, 2]);
});

test("stop_finalChunk_isEmptyAndDeliveredLast", async () => {
  const { mic, chunks, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);

  await mic.stop();

  assert.equal(chunks.at(-1).final, true);
  assert.equal(chunks.at(-1).bytes.length, 0);
  assert.equal(mic.recording, false);
});

test("stop_releasesTheMicrophoneTracks", async () => {
  const { mic, stream, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);

  await mic.stop();

  assert.equal(stream.tracks[0].stopped, true);
});

test("record_emptyBlob_isSkippedWithoutConsumingASeq", async () => {
  const { mic, recorders, chunks, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);

  recorders[0].emit([]);
  await mic.stop();

  assert.deepEqual(
    chunks.map((c) => c.seq),
    [0, 1],
  );
});

test("stop_logsChunkCountAndBytesNotAudio", async () => {
  const { mic, recorders, log, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  recorders[0].emit([1, 2, 3]);

  await mic.stop();

  assert.deepEqual(log.named("web.mic.recording.stopped")[0].fields, {
    chunks: 3,
    bytes: 4,
    mime: "audio/webm;codecs=opus",
    ms: 0,
    muted: false,
    app_muted: false,
    peak: 410,
    rms: 120,
  });
});

test("stop_reportsHowLongItRecordedAndWhetherTheTrackWasMuted", async () => {
  const { mic, stream, clock, log, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  clock.ms += 5200;
  stream.tracks[0].muted = true;

  await mic.stop();

  const { ms, muted } = log.named("web.mic.recording.stopped")[0].fields;
  assert.deepEqual({ ms, muted }, { ms: 5200, muted: true });
});

test("record_logsTheTrackStateItStartsWith", async () => {
  const { mic, stream, log, onChunk } = setup();
  stream.tracks[0].muted = true;
  await mic.acquire();

  mic.record(onChunk);

  assert.deepEqual(log.named("web.mic.track.checked")[0].fields, { state: "live", muted: true });
});

test("record_trackMutesOrEndsMidRecording_logsWarnings", async () => {
  const { mic, stream, log, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);

  stream.tracks[0].onmute();
  stream.tracks[0].onunmute();
  stream.tracks[0].onended();

  assert.equal(log.named("web.mic.track.muted")[0].level, "warn");
  assert.equal(log.named("web.mic.track.unmuted").length, 1);
  assert.equal(log.named("web.mic.track.ended")[0].level, "warn");
});

test("stop_detachesTrackListenersSoALaterMuteIsNotLogged", async () => {
  const { mic, stream, log, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  const track = stream.tracks[0];

  await mic.stop();

  assert.equal(track.onmute, null);
  assert.equal(log.named("web.mic.track.muted").length, 0);
});

test("cancel_deliversNothingFurtherAndReleasesTracks", async () => {
  const { mic, stream, chunks, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);

  await mic.cancel();

  assert.equal(chunks.length, 0);
  assert.equal(stream.tracks[0].stopped, true);
  assert.equal(mic.recording, false);
});

test("cancel_afterAcquireBeforeRecord_releasesTracks", async () => {
  const { mic, stream } = setup();
  await mic.acquire();

  await mic.cancel();

  assert.equal(stream.tracks[0].stopped, true);
});

test("cancel_whenIdle_isANoOp", async () => {
  const { mic } = setup();

  await mic.cancel();

  assert.equal(mic.recording, false);
});

test("stop_longRecordingWithFarTooFewChunks_marksTheFinalChunkStalled", async () => {
  const { mic, clock, recorders, chunks, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  recorders[0].emit([1, 2]);
  clock.ms += 5400;

  await mic.stop();

  assert.equal(chunks.at(-1).final, true);
  assert.equal(chunks.at(-1).stalled, true);
});

test("stop_aboutOneChunkPerSecond_isNotStalled", async () => {
  const { mic, clock, recorders, chunks, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  for (let i = 0; i < 5; i += 1) recorders[0].emit(bytes(22000));
  clock.ms += 6000;

  await mic.stop();

  assert.equal(chunks.at(-1).stalled, false);
});

// Was "stop_shortRecording_isNeverStalled", which promised the chunk rule's
// blind spot: a clip under six seconds went out however empty it was. The byte
// rule closes it. A tap too quick to judge is still spared, below.
test("stop_shortRecordingThatHeardNothing_isStalled", async () => {
  const { mic, clock, chunks, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  clock.ms += 1500;

  await mic.stop();

  assert.equal(chunks.at(-1).stalled, true);
});

test("setMuted_whileRecording_silencesTheTrackWithoutStopping", async () => {
  const { mic, stream, onChunk, recorders } = setup();
  await mic.acquire();
  mic.record(onChunk);

  mic.setMuted(true);

  assert.equal(stream.tracks[0].enabled, false);
  assert.equal(recorders[0].state, "recording");
  mic.setMuted(false);
  assert.equal(stream.tracks[0].enabled, true);
});

test("setMuted_beforeAcquire_appliesToTheNextStream", async () => {
  const { mic, stream } = setup();

  mic.setMuted(true);
  await mic.acquire();

  assert.equal(stream.tracks[0].enabled, false);
});

test("setMuted_isLoggedWithoutAudio", () => {
  const { mic, log } = setup();

  mic.setMuted(true);

  assert.deepEqual(log.named("web.mic.muted")[0].fields, { muted: true });
});

// Found on the iPhone, 2026-11-17: a stalled recording delivers 1-2 chunks
// and then nothing, however long it runs. It was only noticed when the user
// tapped Done, so a whole dictation was lost (bridge log: up to 40 s).
test("record_chunksStopArriving_endsTheRecordingAsStalledWithoutWaitingForTheTap", async () => {
  const { mic, clock, recorders, chunks, fire, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  recorders[0].emit([1]);
  recorders[0].emit([2]);
  clock.ms += STALL_WATCH_MS;

  fire();
  await mic.finished;

  assert.equal(recorders[0].state, "inactive", "the recorder was stopped");
  assert.equal(chunks.at(-1).final, true);
  assert.equal(chunks.at(-1).stalled, true);
});

test("record_chunksStillArriving_leavesTheRecordingAlone", async () => {
  const { mic, clock, recorders, chunks, fire, timers, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  for (let i = 0; i < 5; i += 1) recorders[0].emit(bytes(22000));
  clock.ms += STALL_WATCH_MS;

  fire();

  assert.equal(recorders[0].state, "recording");
  assert.deepEqual(chunks.filter((c) => c.final), []);
  assert.ok(timers.pending, "the watch is armed again for the rest of the recording");
});

test("record_theWatch_isDroppedWhenTheRecordingEnds", async () => {
  const { mic, clock, recorders, timers, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  recorders[0].emit([1]);
  clock.ms += 500;

  await mic.stop();

  assert.equal(timers.pending, null, "nothing is left to fire after the mic is released");
});

test("cancel_whileWatching_dropsTheWatch", async () => {
  const { mic, recorders, timers, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  recorders[0].emit([1]);

  await mic.cancel();

  assert.equal(timers.pending, null);
});

// Found on the iPhone, 2026-11-29: capture died while the track still read
// live and unmuted, and the clips were too short for the chunk rule to judge.
// Six turns in a row reached Whisper at 0.4-3.6 KB/s and came back as
// "Thank you" (bridge log; docs/tech-debt.md). Healthy clips run 18-25 KB/s.
test("stop_chunksOnTimeButCarryingNoAudio_marksTheFinalChunkStalled", async () => {
  const { mic, clock, recorders, chunks, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  // Three chunks in 3.4 s passes the chunk rule; 1170 bytes is silence.
  for (let i = 0; i < 3; i += 1) recorders[0].emit(bytes(390));
  clock.ms += 3400;

  await mic.stop();

  assert.equal(chunks.at(-1).stalled, true);
});

test("stop_shortRecordingCarryingRealAudio_isNotStalled", async () => {
  const { mic, clock, recorders, chunks, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  for (let i = 0; i < 3; i += 1) recorders[0].emit(bytes(13000));
  clock.ms += 1800;

  await mic.stop();

  assert.equal(chunks.at(-1).stalled, false);
});

test("stop_atTheSilenceThreshold_isNotStalled", async () => {
  const { mic, clock, recorders, chunks, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  recorders[0].emit(bytes(SILENT_BYTES_PER_S * 2));
  clock.ms += 2000;

  await mic.stop();

  assert.equal(chunks.at(-1).stalled, false, "a clip exactly at the threshold is kept");
});

test("stop_tapTooQuickToJudge_isNotStalled", async () => {
  const { mic, clock, chunks, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  clock.ms += 400;

  await mic.stop();

  assert.equal(chunks.at(-1).stalled, false, "an accidental tap is not a mic fault");
});

test("record_capturingSilence_endsTheRecordingWithoutWaitingForTheTap", async () => {
  const { mic, clock, recorders, chunks, fire, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  for (let i = 0; i < 5; i += 1) recorders[0].emit(bytes(400));
  clock.ms += STALL_WATCH_MS;

  fire();
  await mic.finished;

  assert.equal(recorders[0].state, "inactive", "the recorder was stopped");
  assert.equal(chunks.at(-1).stalled, true);
});

test("record_stallingOnSilence_logsTheBytesItHeard", async () => {
  const { mic, clock, recorders, log, fire, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  for (let i = 0; i < 5; i += 1) recorders[0].emit(bytes(400));
  clock.ms += STALL_WATCH_MS;

  fire();
  await mic.finished;

  assert.equal(log.named("web.mic.recording.stalling")[0].fields.bytes, 2000);
});

// The stream's own level is the only reading that separates a dead stream from
// a recorder that drops good audio: both leave a near-empty clip
// (docs/plans/active/plan-client-diagnostics.md).
test("record_measuresTheStreamItIsRecording", async () => {
  const { mic, stream, level, onChunk } = setup();
  await mic.acquire();

  mic.record(onChunk);

  assert.deepEqual(level.watched, [stream]);
});

test("stop_logsWhatTheStreamCarried", async () => {
  const { mic, log, recorders, onChunk } = setup({ level: fakeLevel({ peak: 0, rms: 0 }) });
  await mic.acquire();
  mic.record(onChunk);
  recorders[0].emit(bytes(22000));

  await mic.stop();

  const { peak, rms } = log.named("web.mic.recording.stopped")[0].fields;
  assert.deepEqual({ peak, rms }, { peak: 0, rms: 0 }, "a dead stream is the fault being hunted");
});

test("stop_logsTheAppsOwnMuteBesideTheTracks", async () => {
  const { mic, log, recorders, onChunk } = setup();
  await mic.acquire();
  mic.setMuted(true);
  mic.record(onChunk);
  recorders[0].emit(bytes(22000));

  await mic.stop();

  const fields = log.named("web.mic.recording.stopped")[0].fields;
  assert.equal(fields.app_muted, true, "our toggle, which disables the track");
  assert.equal(fields.muted, false, "the track's own property, which stays false");
});

test("stop_stopsMeasuringTheStream", async () => {
  const { mic, level, recorders, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  recorders[0].emit(bytes(22000));

  await mic.stop();

  assert.equal(level.stops, 1);
});

test("record_withoutAnyLevel_logsNullRatherThanZero", async () => {
  const { mic, log, recorders, onChunk } = setup({ level: null });
  await mic.acquire();
  mic.record(onChunk);
  recorders[0].emit(bytes(22000));

  await mic.stop();

  const { peak } = log.named("web.mic.recording.stopped")[0].fields;
  assert.equal(peak, null, "nothing measured it, which is not the same as silence");
});

test("record_stallingOnSilence_logsThePeakItHeard", async () => {
  const { mic, clock, recorders, log, fire, onChunk } = setup({ level: fakeLevel({ peak: 0, rms: 0 }) });
  await mic.acquire();
  mic.record(onChunk);
  for (let i = 0; i < 5; i += 1) recorders[0].emit(bytes(400));
  clock.ms += STALL_WATCH_MS;

  fire();
  await mic.finished;

  assert.equal(log.named("web.mic.recording.stalling")[0].fields.peak, 0);
});

test("cancel_stopsMeasuringTheStream", async () => {
  const { mic, level, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);

  await mic.cancel();

  assert.equal(level.stops, 1);
});

// `recording.stopped` now fills the protocol's eight-field payload exactly.
// A ninth field would be dropped by `MAX_FIELDS` without a word, which is the
// same silent loss that hid the mute state (docs/tech-debt.md, 2026-11-29).
test("stop_itsShippedLog_fitsTheProtocolsFieldLimit", async () => {
  const { mic, log, recorders, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  recorders[0].emit(bytes(22000));
  await mic.stop();
  const { event, fields } = log.named("web.mic.recording.stopped")[0];

  const shipped = toClientLog("info", event, fields);

  assert.deepEqual(
    Object.keys(shipped.payload.fields).sort(),
    Object.keys(fields).sort(),
    "every field the mic logs survives the trip; raise the cap on both sides to add one",
  );
});

// A WebKit report has turning the processing off fixing a broken capture, so
// a stalled host is worth one try without it. Only after a stall: the
// processing is wanted where capture works, and echo cancellation especially,
// because the phone plays the reply through the same speaker.
test("acquire_firstTime_asksForPlainAudio", async () => {
  const asked = [];
  const { mic } = setup({ getUserMedia: async (c) => (asked.push(c), new FakeStream()) });

  await mic.acquire();

  assert.deepEqual(asked, [{ audio: true }]);
});

test("acquire_afterAStalledRecording_asksWithoutAudioProcessing", async () => {
  const asked = [];
  const { mic, clock, recorders, onChunk } = setup({ getUserMedia: async (c) => (asked.push(c), new FakeStream()) });
  await mic.acquire();
  mic.record(onChunk);
  clock.ms += 4000;
  await mic.stop();

  await mic.acquire();

  assert.deepEqual(asked.at(-1), { audio: RELAXED_AUDIO });
});

test("acquire_afterAHealthyRecording_keepsTheProcessing", async () => {
  const asked = [];
  const { mic, clock, recorders, onChunk } = setup({ getUserMedia: async (c) => (asked.push(c), new FakeStream()) });
  await mic.acquire();
  mic.record(onChunk);
  recorders[0].emit(bytes(22000));
  clock.ms += 1000;
  await mic.stop();

  await mic.acquire();

  assert.deepEqual(asked.at(-1), { audio: true }, "Safari records fine; do not change what works");
});

test("stop_stalling_logsThatItWillRelaxTheConstraints", async () => {
  const { mic, clock, log, onChunk } = setup();
  await mic.acquire();
  mic.record(onChunk);
  clock.ms += 4000;

  await mic.stop();

  assert.equal(log.named("web.mic.constraints.relaxed").length, 1);
});
