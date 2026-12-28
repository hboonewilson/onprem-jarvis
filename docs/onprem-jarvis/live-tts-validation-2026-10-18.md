# Live validation of TTS constraints

Date: 2026-10-18. Supplement to `research-tts-constraints-2026-10-18.md`.
The baseline for `docs/plans/completed/plan-speech-routing-optimization.md`;
the bridge-to-speech correlation gap noted under "Method" was closed by its
layer 1.

## Findings, as measured on 2026-10-18

All 24 turns succeeded. All 24 timelines joined to a synthesis diagnostic.
No capped unit occurred in this ordinary-prompt workload, and worker queue
wait p90 was approximately 0.003 ms: service contention did not explain its
delays.

| Prompt, text and voice combined | n | First audio p50 | First audio p90 | Text-final to first output p50 | Turns with estimated gap >250 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Short | 8 | 3.49 s | 5.57 s | 1.45 s | 0/8 |
| Medium | 8 | 4.14 s | 6.21 s | 1.55 s | 8/8 |
| Long | 8 | 6.25 s | 7.06 s | 3.91 s | 0/8 |

Overall voice p50/p90 was 4.15/6.58 s; text was 5.41/6.21 s. With 12 turns
per mode and 8 per prompt, tail estimates are coarse: prompt p90 is the
maximum of eight observations. Agent replies vary, and an isolated fresh
session differs from earlier shared-session runs. These are current workload
measurements, not proof of a causal speedup against the old 8.09 s baseline.

**The immediate exposed weakness is continuity on uneven units.** Every
medium reply had an estimated gap over 250 ms; the largest was 2.58 s.
The long replies had a worst gap of only 0.12 s despite their later start.
For one medium turn, the first segment contained 2.4465 s of audio, covering
1.9572 s at 1.25x. Segment two arrived 4.54 s later, leaving 2.5828 s without
audio. It contained 7.3265 s of speech. Faster first output alone does not
solve that imbalance.

**Pipelining has measurable but modest apparent headroom here.** A conservative
punctuation detector over redacted client deltas placed the first sentence
0.283 s before final text at the median medium reply, and 0.398 s before final
text at the median long reply. The respective observed maxima were 0.726 s
and 0.771 s. Short replies had no complete sentence released before final
text, consistent with the stream redactor withholding the last token.
This is an optimistic proxy for an equivalent first synthesis unit, not its
exact readiness: the worker may join or split sentences, and safe incremental
redaction must be preserved. This evidence reduces the priority of pipelining
relative to the earlier unverified 0.7–1.0 s expectation.

In Goldratt's terms, first protect continuous supply at the worker/player
boundary, then exploit the remaining overlap. A first-unit size heuristic
based on character count does not guarantee enough queued audio to cover
the next unit. Investigate unit boundaries and buffering with these concrete
gap cases before elevating the model or changing hardware. If rendering
speed remains limiting afterward, the Talker is still the next profiling
candidate.

## Fixed-text reproduction

Seven additional direct TTS calls completed successfully: three repeats of
each uneven-sentence fixture and one known runaway trigger. Each request was
identified as `latency-fixed` in HTTP logs; its synthesis diagnostics were
matched within the speech service by trace ID. No agent was involved.

| Fixture | Repeats | First output | Largest estimated gap per call |
| --- | ---: | --- | --- |
| 46-character first sentence, then 212-character sentence without internal clause breaks | 3 | 1.97–2.08 s | 5.77–5.93 s |
| Same explanation with added clause breaks | 3 | 1.97–2.00 s | 1.81–1.91 s |
| Known runaway date sentence | 1 | 9.39 s | Not applicable: one segment |

The first fixture remained two units even though the second exceeded the
nominal 100-character ramp threshold. The clause variant became four units,
but still included a 124-character unit after a short unit. This confirms
that the ramp is advisory: absent suitable cuts, or when the next cut is
beyond the target, the unit can exceed the intended supply budget. Characters
also predict audio duration imperfectly. Simply adding punctuation is not a
proven fix and changes prosody; the fixture comparison isolates the mechanism.

The known trigger, “The review was October 15, 2026.”, still produces about
15.28 seconds of audio and takes 9.39 seconds to return. The service logs
`capped_units: 1`, confirming that the existing counter detects it. This
reproduction establishes continued exposure, not its incidence in normal use.

The next implementation investigation should therefore compare bounded unit
splitting and duration-aware playback buffering on these saved gap cases,
with the voice/prosody check required by the project. Buffering trades startup
delay for continuity; it is not a free speedup. Include runaway/truncation
cases in acceptance tests. Only after that should the smaller measured
pipelining opportunity be ranked against Talker acceleration.

## Method

- Real calls against the resident speech service and OpenClaw gateway,
  through a temporary loopback bridge on port 18081 with its own agent
  session, so the phone's conversation was untouched. No production service
  was restarted. Tailnet transport and phone playback were not measured.
- Short, medium and long prompts, text and voice, four times each: 24 turns.
  Gaps were simulated at 1.25× from each segment's arrival and its ffprobe
  duration: supply-gap estimates, not recordings of phone silence.
- Stage times come from `bridge.turn.timeline`, joined to the driver by turn
  id. At the time, bridge and speech logs shared no trace ids; synthesis
  diagnostics were joined by timestamp window, which is ambiguous under
  overlapping callers.
- The temporary bridge ran without history and file watching.
- 375 existing targeted tests passed. Raw artifacts (not in git):
  `runs/live-review-2026-10-18/`.
