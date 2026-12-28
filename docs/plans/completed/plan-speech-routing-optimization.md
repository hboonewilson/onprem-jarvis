# Plan: speech routing optimization

Status: **done** (2026-10-18). Layers 1 and 3 merged to main (`7bccc3d`,
`3583af4`). Still open: phone listening for the new unit cadence, phone
playback measurement, and the date runaway.

## Goal

Reduce the wait for useful, continuous speech without changing the voice,
the complete written reply, the spoken-length budget or cancellation. Work in
layers: traceability, then investigation, then one measured change at a time.

Baseline: `docs/onprem-jarvis/live-tts-validation-2026-10-18.md` (24/24
turns; voice first output p50/p90 4.15/6.58 s; every medium reply had a
simulated playback gap, up to 2.58 s).

## What shipped

- **Layer 1, traceability.** Trace context propagates bridge to speech; each
  speech request and segment carries a request id through the worker's logs;
  the latency report joins by identity, with a timestamp fallback for old
  logs only. Design: `docs/design/design-speech-tracing.md`.
- **Layer 2, investigation.** A versioned corpus
  (`tests/fixtures/speech_constraints.json`), `scripts/speech-investigate.py`
  and a playback-supply calculator (`latency/playback.py`). Findings:
  `docs/onprem-jarvis/speech-routing-layer2-2026-10-18.md`.
- **Layer 3, bounded units.** `bounded_units` replaces `ramp_units` in the
  worker: a first unit near 60 characters, later units sized to the queued
  audio (ratio 1.05, at most 80 characters), cut at a clause, else between
  words. Report: `docs/onprem-jarvis/speech-routing-layer3-2026-10-18.md`.

## Decision log

- 2026-10-18: Layer 1 verified live: 6/6 turns and all 9 STT/TTS requests
  joined by identity; two concurrent calls kept distinct ids, and one's 1.48 s
  queue wait was attributed correctly. No collector is configured: the live
  proof is structured logs.
- 2026-10-18: Layer 2 reproduced 5.6-5.9 s gaps after a short first unit
  followed by a long clause-free one, and 3/3 runaways on the known date
  sentence. An interrupted long unit made the next request wait 8.34 s, a
  short one 1.42 s: cancellation happens only between units.
- 2026-10-18: The user approved layer 3. Priority: speech that starts soon,
  then no awkward pauses.
- 2026-10-18: Gates set before the runs, all passed by the refined candidate:
  long-first start 8.41 → 2.70 s, acknowledgement 8.42 → 2.94 s, the 5.80 s
  and 1.84 s gaps gone, short replies unchanged, no new capped units.
  Rendering costs 13-20% more in the changed cases.
- 2026-10-18: **Ratio 1.2 → 1.05.** The first candidate left a 0.93 s silence
  where a 0.44 s supply gap met a pause in the speech.

## Gotchas

- Exact PCM parity is not expected when unit boundaries move; the checkpoint,
  speaker and sampling settings stay the same. Unchanged cases stay
  byte-identical.
- Gaps here are simulated at 1.25x from unit arrival, not heard on a phone.
- `ramp_units` stays in `speech_worker/units.py` for rollback; the steps are in
  the layer 3 report.
- Stop the speech service before the torch tests: a second model copy can run
  the 8 GB card out of memory.
