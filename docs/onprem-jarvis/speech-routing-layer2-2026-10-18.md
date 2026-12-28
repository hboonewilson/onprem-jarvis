# Speech routing optimization: layer 2, initial investigation

Date: 2026-10-18. Branch: `speech-routing-optimization`, merged.
Layer 1 is implemented and verified; this records the first layer 2
experiments, run on the `ramp_units` policy. Layer 3
(`speech-routing-layer3-2026-10-18.md`) acted on them.

## What traceability established

Six isolated live turns joined by identity; all nine STT/TTS requests kept
their ids and trace ids through worker and segment logs; two overlapping
requests stayed distinct, one correctly showing a 1.48 s queue wait. No
collector is configured: the live proof is structured logs. Two diagnostic
cases are now tested: early closure closes the wrapped stream at once, and an
observed disconnect is distinct from delivery followed by a close.

## Fixed-text measurements

The new `scripts/speech-investigate.py` uses the existing speech client and
service, checking response request IDs before accepting results. The corpus is
`tests/fixtures/speech_constraints.json`. Three repeats of five cases produced
15 successful calls, all joined to service diagnostics by request ID and
verified against their propagated trace IDs. Worker queue wait was negligible
(maximum under 0.003 ms), isolating generation and unit supply from contention.

| Case | First complete audio unit, range | Largest simulated gap per call, range | Capped calls |
| --- | --- | --- | --- |
| Short sentence | 1.38–1.49 s | 0 | 0/3 |
| Short sentence then long sentence without clause breaks | 2.01–2.03 s | 5.57–5.94 s | 0/3 |
| Same explanation with clause breaks | 1.95–2.03 s | 1.65–1.88 s | 0/3 |
| Known runaway date sentence | 9.42–9.63 s | Single unit | 3/3 |
| Date control sentence | 2.47–2.50 s | Single unit | 0/3 |

These are deterministic fixed-text reproductions, not a representative estimate
of real-world p90 or runaway incidence. Gaps are calculated from complete-unit
arrival and ffprobe durations at 1.25x consumption. Durations are probed after
arrival collection, avoiding receiver measurement stalls. Actual phone startup,
decoding and audible gaps have not been measured in this layer.

The no-clause case produces a 46-character first unit and a 212-character
second unit. The clause case produces units of 46, 30, 124 and 58 characters.
This confirms the ramp's target is not a hard bound when suitable cuts are
absent or beyond the target; character length also imperfectly predicts sound
duration. Punctuation alone did not eliminate the supply failure.

For one no-clause call, unit two arrived about 8.49 s after unit one. Unit one's
3.2465 s of audio covers only 2.5972 s at 1.25x. Closing that gap at the same
boundaries would need roughly 3.3x faster second-unit delivery. A hypothetical
1.5x render improvement alone would still leave a substantial gap. This is
an inference from the timing sequence, not a measured acceleration result.

`latency/playback.py` also computes the minimum extra initial buffering that
would remove supply gaps for an already measured sequence. For these cases
it equals the total gaps. This relocates waiting to startup; it is not a free
speedup or a prediction that future renders will follow the same schedule.

## Interruptions reveal the same constraint

Two controlled experiments closed the HTTP stream just after the first unit,
then immediately requested the short reply “Hello there.” Correlation IDs
separated the abandoned job from its successor throughout the worker logs.

| Abandoned stream | Successor queue wait | Successor first audio |
| --- | --- | --- |
| No-clause case: long second unit already rendering | 8.34 s | 9.06 s |
| Clause case: short second unit already rendering | 1.42 s | 2.12 s |

In the clause case, the worker completed unit two, then reported cancellation
before rendering units three/four. In the no-clause case, the long second unit
was also the last: the worker completed it normally after the HTTP consumer
had left. A finished HTTP request therefore does not prove that GPU work is
finished. The unit boundary limits how quickly cancellation can free the worker,
consistent with the existing between-unit cancellation check in `models.py`.
Each cancellation case is one observation, not a tail-latency distribution.

## Next investigation and change ranking

1. Keep these exact gap and interruption cases as acceptance workloads. Compare
   bounded unit splitting against buffering, measuring startup, continuity and
   abort-to-next-turn latency together. Changed unit boundaries require the
   project's prosody/voice check.
2. Evaluate runaway handling with the control sentence and ordinary dates,
   measuring truncation and intelligibility as well as duration. The counter
   correctly detects the trigger; it does not itself prevent the delay.
3. Measure availability of the actual first synthesis unit in agent deltas.
   The earlier punctuation-based overlap estimate is only a proxy. Keep
   redaction and unit joining/splitting semantics intact.
4. Obtain phone playback observations and a larger representative baseline
   before ranking final user-facing gains. Profile the Talker if rendering
   still limits the improved supply schedule. Batching remains parked.

At the end of layer 2, no speech-speed tweak had been applied. This evidence favors
unit-supply scheduling and bounded cancellation latency over a hardware change
or prioritizing a small pipelining gain.

## Reproduce and inspect

```bash
.venv/bin/python scripts/speech-investigate.py --repeat 3 \
  --cases short uneven_no_clause uneven_with_clauses known_runaway date_control \
  --out runs/speech-corpus
.venv/bin/python scripts/speech-investigate.py --cases uneven_no_clause --repeat 1 \
  --cancel-after-first --out runs/cancel-long-unit
.venv/bin/python scripts/speech-investigate.py --cases uneven_with_clauses --repeat 1 \
  --cancel-after-first --out runs/cancel-short-unit
.venv/bin/python scripts/speech-investigate.py --cases short --repeat 2 \
  --concurrency 2 --out runs/concurrent-speech
```

Each JSONL record contains the request and correlation IDs needed to find
`speech.worker.request.started`, `speech.segment.sent`, `speech.synthesis.completed`
and `speech.request.finished` in the user journal. Do not match concurrent
requests by timestamps. A deliberately interrupted request can have HTTP status
200 because streaming had already started; inspect the delivery and worker
outcomes separately.

The layer 3 corpus adds `long_first` and `acknowledgement`. The explicit case
list above reproduces the original five-case layer 2 workload.

Evidence (local, not in git): `runs/layer1-verification-2026-10-18/` and
`runs/layer2-*-2026-10-18/`.
