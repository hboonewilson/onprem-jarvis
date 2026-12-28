# TTS startup shadow

Date: 2026-10-23. A record of the measurement, not a current instruction.

Browser playback stays buffered until the reply is complete
([design](design-preservation-and-buffering.md)). The bridge logs, timing
only, when an earlier start *would* have begun and whether it would have
starved, so earlier startup can be judged without making anyone hear its
pauses.

It observes the bridge delivery stage only. Sentence splitting, inference,
the wire protocol, the UI and playback rate are unchanged.

## How it works

`src/onprem_jarvis/bridge/startup_shadow.py` (`DeliveryShadow`) builds fresh policy
state for each successful synthesis. After a segment has been sent, it reads
the Ogg/Opus granule duration minus the codec pre-skip
(`src/onprem_jarvis/core/startup.py`, `opus_duration`) and records its monotonic
arrival time. Unsupported, chained or truncated containers make the trial
ineligible for an early start. No decoder, subprocess or wire change.

Policies: `reserve_4s`, `reserve_6s`, `reserve_8s` (start once that many
seconds of playable audio at 1.25× are queued) and `predicted_6s`. The
predictor needs two observed interarrival intervals, then requires queued
audio to cover the larger of 6 s or 1.5 × the largest observed interval + 1 s.
It never uses future arrivals or durations.

Events (no text or audio):

- `bridge.tts.segment.observed`: turn, segment, `arrival_ms` since the
  synthesis request, `duration_ms` (-1 if unknown).
- `bridge.tts.startup.shadow`: turn, policy, `saved_ms`, `gap_ms`, segments,
  unknown_duration.

Only completed replies get a policy summary; interrupted/failed replies may
log segment observations but are not trials. Cached replay is excluded.
`saved_ms` compares the hypothetical start with completed bridge delivery;
`gap_ms` sums starvation after that start. Exclude unknown-duration trials.

This is a server-side approximation. It leaves out network delay, browser
decoding, gaps between separate audio files, hardware startup and silences
inside a render. A browser-side measurement is needed before any adaptive
playback gate.

## Replay results

48 saved renders (24 sentence-policy, 24 bounded), four policies, three
timing conditions: 576 outcomes, no LLM or GPU. Sentence-policy results on
original timings:

| Policy | Earlier starts / 24 | Replies with supply gaps | Maximum saving | Maximum gap |
| --- | --- | --- | --- | --- |
| 4 s queued | 2 | 2 | 8.98 s | 0.662 s |
| 6 s queued | 2 | 0 | 2.879 s | 0 s |
| 8 s queued | 2 | 0 | 2.879 s | 0 s |
| Predicted, minimum 6 s | 0 | 0 | 0 s | 0 s |

Stress replays added 2 or 5 s to each later render interval. The 4 s policy
still stalled (up to 5.668 s under +5 s); the others had no gaps in this
dataset. Most sentence-policy replies have one segment, so the multi-segment
sample is small. A deterministic test shows a 6 s reserve failing on a late
enough next segment: no reserve is a guarantee.

## First live review (2026-10-23)

Six completed synthesis turns (two voice, four text), nine segments, all
durations recognized:

| Shadow policy | Earlier starts (>100 ms) | Maximum saving | Predicted supply gaps |
| --- | --- | --- | --- |
| 4 s reserve | 1 / 6 | 3.717 s | 0 |
| 6 s reserve | 0 / 6 | ≤1 ms | 0 |
| 8 s reserve | 0 / 6 | ≤1 ms | 0 |
| Predicted, minimum 6 s | 0 / 6 | 0 | 0 |

No reply had three segments, so the predictor never gained confidence; the
6 s and 8 s zero-gap results say little about safety. Two replies started with
4.12 s of audio (3.30 s at 1.25×) and waited about 6 s for the next segment:
immediate play would have stalled 2.8 and 2.7 s, and the 4 s policy correctly
waited.

The slowest turn was upstream of TTS: 28.6 s from agent dispatch to first
text, 7.2 s of TTS. Medians: agent-to-final 5.3 s, TTS 5.8 s. Delivery
completion to the client's play request was 52–224 ms.

Decision: keep whole-reply playback. Four seconds looked good once live but
stalled in replay. Investigate the slow agent stage, collect more
multi-segment timings, and add a browser shadow observer before trying an
opt-in adaptive start.

## Reproduce

```bash
PYTHONPATH=src .venv/bin/python scripts/replay-tts-startup.py \
  --manifest runs/tts-sentence-all-2026-10-23.json \
  --out runs/tts-startup-shadow-2026-10-23/replay.json
```

`runs/` is a git-ignored local artifact directory on the GPU host (saved audio,
timings, and the live review's `runs/tts-startup-shadow-live-2026-10-23/timings.json`).
Tests: `tests/unit/core/test_startup.py`,
`tests/unit/bridge/test_startup_shadow.py` (malformed containers, pre-skip,
unknown durations, causal prefix equivalence, prediction, underruns,
unchanged delivery).
