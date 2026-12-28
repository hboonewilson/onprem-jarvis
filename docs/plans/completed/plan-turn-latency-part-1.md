# Plan: turn latency, worked by the Theory of Constraints

Status: **done** (2026-10-15), continued in
[[plan-turn-latency-part-2]]. Step 1 named synthesis the
constraint; the code predictor CUDA graph
([[plan-predictor-cuda-graph]]) and sentence-by-sentence playback
([[plan-sentence-playback]]) followed. The full findings, with
tables: `docs/onprem-jarvis/findings-turn-latency.md`.

## The rule

This work follows Goldratt's *The Goal*. A turn passes through one chain of
dependent stages, and one of them limits the whole chain. **Speeding up any
other stage is a local optimization.** So:

1. **Identify** the constraint by measuring, never by guessing.
2. **Exploit** it: stop it wasting time, before spending anything on it.
3. **Subordinate** everything else to it: no stage may make it wait.
4. **Elevate** it: invest only if steps 2-3 were not enough.
5. **Repeat**: measure again once it moves.

## The metric

- **Time to first audio (TTFA):** the send tap (end of recording) to reply
  audio starting on the phone. **p50 and p90 over at least 20 turns**, never
  one run. A change is judged only by TTFA, never by its own stage's speed.
- Secondary: **time to text**, send to `reply.final` on screen.
- **The voice does not change** without a parity check (decoded PCM identical)
  or the user's ear.

## The chain of one voice turn

| # | Stage | Boundary |
| --- | --- | --- |
| 1 | Upload the recording | `mic.recording.stopped` → bridge has the final chunk |
| 2 | Transcribe | `bridge.speech.transcribed` |
| 3 | Agent, to first token | run started → first `reply.delta` |
| 4 | Agent, rest of reply | first delta → run finished |
| 5 | Shape and synthesize | queue / render / encode, from worker diagnostics |
| 6 | Send audio to the phone | → `bridge.turn.spoken` |
| 7 | Phone starts playback | `player.playback.started`, at the bridge's receive time |

Text turns skip 1-2 and are measured separately.

## What shipped

- One `bridge.turn.timeline` line per turn, with every stage boundary.
- `scripts/turn-driver.py` (fixed voice and text turns through the real bridge
  over the tailnet) and `scripts/turn-report.py` (p50/p90 per stage), on
  `onprem_jarvis.latency`.
- `scripts/profile-synthesis.py`, which times Qwen's internals.

## Decision log

- 2026-10-15: **Synthesis is the constraint**: 69% of TTFA in the median turn
  (voice TTFA p50 10.1 s, p90 17.3 s; synthesis 7.5 / 14.4 s). Rendering took
  1.21 s per second of audio, and the GPU was busy only 34% of the time: the
  code predictor's 15 sequential steps per frame were 68% of each frame.
- 2026-10-15: Cancel-on-supersede shipped as the first exploit (a turn nobody
  will hear stops rendering).
- 2026-10-15: Elevate by CUDA graph before batching: per-step overhead was
  the bigger lever, and batching does not shorten the first sentence.

## Gotchas

- The driver shares the phone's OpenClaw voice session unless given its own
  key, which inflates that session's history and confounds comparisons.
- Prompt labels do not predict reply length: "medium" drew longer replies than
  "long". Compare by audio length.
- "The review was October 15, 2026." is a deterministic Qwen runaway: about
  15 s of audio instead of 4. Count runaways in the p90.
- Raw results are in `runs/` (not in git).
