import assert from "node:assert/strict";
import { test } from "node:test";

import { FULL_SCALE, Level, SAMPLE_MS } from "../../../../web/core/level.js";

/** An analyser that hands back the reads it was given, in order. */
function fakeAnalyser(reads) {
  const analyser = {
    closed: false,
    left: [...reads],
    read() {
      return analyser.left.length > 0 ? Float32Array.from(analyser.left.shift()) : new Float32Array(0);
    },
    close() {
      analyser.closed = true;
    },
  };
  return analyser;
}

function setup({ reads = [], createAnalyser } = {}) {
  const analyser = fakeAnalyser(reads);
  const timers = { pending: null, cleared: 0 };
  const level = new Level({
    createAnalyser: createAnalyser ?? (() => analyser),
    setTimer: (fn, ms) => {
      timers.pending = { fn, ms };
      return timers;
    },
    clearTimer: () => {
      timers.pending = null;
      timers.cleared += 1;
    },
  });
  const tick = () => {
    const due = timers.pending;
    timers.pending = null;
    due?.fn();
  };
  return { level, analyser, timers, tick };
}

test("peak_beforeWatching_isNullRatherThanZero", () => {
  const { level } = setup();

  assert.equal(level.peak, null, "a zero would read as 'the mic heard nothing'");
  assert.equal(level.rms, null);
});

test("watch_withoutWebAudio_leavesTheReadingsNull", () => {
  const { level, timers } = setup({ createAnalyser: () => null });

  level.watch({});

  assert.equal(level.peak, null);
  assert.equal(level.rms, null);
  assert.equal(timers.pending, null, "nothing to sample, so no timer is armed");
});

test("watch_digitalSilence_peakIsZeroNotNull", () => {
  const { level, tick } = setup({ reads: [[0, 0, 0, 0]] });

  level.watch({});
  tick();

  assert.equal(level.peak, 0, "the stream was read and carried nothing");
  assert.equal(level.rms, 0);
});

test("watch_fullScaleSignal_peakIsFullScale", () => {
  const { level, tick } = setup({ reads: [[0, 1, 0, -1]] });

  level.watch({});
  tick();

  assert.equal(level.peak, FULL_SCALE);
});

test("watch_negativeSample_peakUsesItsMagnitude", () => {
  const { level, tick } = setup({ reads: [[0, -0.5, 0]] });

  level.watch({});
  tick();

  assert.equal(level.peak, FULL_SCALE / 2);
});

test("watch_quietThenLoud_peakKeepsTheLoudest", () => {
  const { level, tick } = setup({ reads: [[0.1], [0.8], [0.2]] });

  level.watch({});
  tick();
  tick();
  tick();

  assert.equal(level.peak, 800);
});

test("watch_steadySignal_rmsIsItsRootMeanSquare", () => {
  const { level, tick } = setup({ reads: [[0.5, -0.5, 0.5, -0.5]] });

  level.watch({});
  tick();

  assert.equal(level.rms, 500);
});

test("watch_oneLoudSampleAmongQuietOnes_rmsStaysBelowPeak", () => {
  const { level, tick } = setup({ reads: [[1, 0, 0, 0]] });

  level.watch({});
  tick();

  assert.equal(level.peak, FULL_SCALE);
  assert.equal(level.rms, 500, "root mean square of one full sample in four");
});

test("watch_anEmptyRead_isIgnoredRatherThanCountedAsSilence", () => {
  const { level, tick } = setup({ reads: [[0.4], []] });

  level.watch({});
  tick();
  tick();

  assert.equal(level.peak, 400);
});

test("watch_sampling_rearmsTheTimer", () => {
  const { level, timers, tick } = setup({ reads: [[0.1], [0.2]] });

  level.watch({});
  tick();

  assert.ok(timers.pending, "still sampling");
  assert.equal(timers.pending.ms, SAMPLE_MS);
});

test("stop_sampling_stopsAndClosesTheAnalyser", () => {
  const { level, analyser, timers, tick } = setup({ reads: [[0.3]] });
  level.watch({});
  tick();

  level.stop();

  assert.equal(analyser.closed, true);
  assert.equal(timers.pending, null);
});

test("stop_afterARecording_keepsTheReadingsToLog", () => {
  const { level, tick } = setup({ reads: [[0.6]] });
  level.watch({});
  tick();

  level.stop();

  assert.equal(level.peak, 600, "the mic logs what it heard after the recording ends");
});

test("watch_asecondRecording_startsFromNothing", () => {
  const { level, tick } = setup({ reads: [[0.9], [0.1]] });
  level.watch({});
  tick();
  level.stop();

  level.watch({});
  tick();

  assert.equal(level.peak, 100, "the last recording's peak is not carried over");
});

test("stop_whenNeverWatched_doesNothing", () => {
  const { level, timers } = setup();

  level.stop();

  assert.equal(level.peak, null);
  assert.equal(timers.cleared, 0);
});
