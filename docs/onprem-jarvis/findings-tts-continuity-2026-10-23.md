# TTS continuity: measured failures and automated pipeline tests

Date: 2026-10-23, main at `e45656b` plus this suite.
Related: [the full lifecycle](tts-lifecycle-2026-10-21.md).

Since then: the [paired comparison](findings-sentence-tts-comparison-2026-10-23.md)
led to sentence units and whole-reply buffering as the default
([design](design-preservation-and-buffering.md)). "Current" below means the
old 60/80-character bounded policy.

## What the live tests establish

The service then delivered every segment on time and still sounded choppy.
In eleven scripted cases, ten produced audio and one correctly produced none.
There were **zero simulated supply gaps**, but **10 of the 12 internal audio
segment boundaries lacked sentence/clause punctuation**, across six cases.
These are detectable boundary risks, not a complete grammatical classifier.

Examples from actual returned captions:

- `...before starting to` / `speak so the listener...`
- `...molecules in the` / `atmosphere scatter...`
- `...at 10` / `a.m. The result was stable.`

The 60/80-character bounded policy is creating additional model generations
inside coherent phrases. Waiting to play these same files cannot restore the
context lost across generation calls. A slower first audio can be a worthwhile
tradeoff, but it should buy longer coherent generation units as well as reserve
against late delivery.

| Case | Segments | First complete audio | Max modeled supply gap | Mid-phrase cuts | Longest detected silence |
| --- | --- | --- | --- | --- | --- |
| Short | 1 | 1.48 s | 0 | 0 | none >=0.2 s |
| Tiny opener | 2 | 3.03 s | 0 | 1 | 0.835 s |
| Long sentence without clauses | 4 | 2.65 s | 0 | 3 | 0.502 s |
| Uneven sentences | 4 | 3.14 s | 0 | 3 | 0.497 s |
| Quoted sentence | 2 | 2.89 s | 0 | 1 | 0.602 s |
| Abbreviations / decimals | 2 | 2.38 s | 0 | 1 | 0.486 s |
| Unicode | 2 | 9.74 s | 0 | 1 | 10.258 s |

Silence means below -35 dB for >=0.2 s, measured in a decoded 1.25x playback
simulation. It includes leading/trailing silence and is not a judgment that
every pause is unnatural. The Unicode anomaly needs model-output investigation;
this test does not establish its cause or prove repeated/missing words.

A repeat of the tiny-opener and Unicode cases reproduced the same 0.835 s and
10.258 s silence values. With explicit quality limits (no mid-phrase cuts,
maximum silence 1 s), **both tests failed as intended**. The Unicode failure
reported both the phrase boundary and excessive silence. This demonstrates the
suite can catch speech-quality risks despite healthy delivery timings.

Artifacts (git-ignored, local on the GPU host): `runs/tts-pipeline-2026-10-23/`
and `runs/tts-pipeline-repeat-2026-10-23/`; each case folder has a
`playback.wav`, e.g. `runs/tts-pipeline-2026-10-23/unicode/playback.wav`.

This was one baseline per case and one repeat of two cases, not a latency
percentile study. The running service was used as found; no second model was
loaded and no service was restarted. Its deployment revision was not verified
against the test checkout. No runtime synthesis or playback policy changed.

## What is now automated

```mermaid
flowchart LR
    Agent["Scripted agent deltas + final<br/>no LLM"] --> Turn["Real turn controller / reply relay"]
    Turn --> Client["Real SpeechClient / HTTP framing parser"]
    Client --> API["Real speech API preparation<br/>in-memory component suite"]
    API --> Fake["Fake engine / fixture audio"]
    Client --> Live["Running speech service<br/>real worker / Qwen / encoder<br/>opt-in live suite"]
    Fake --> Delivery["Real bridge captions and binary frames"]
    Live --> Delivery
    Delivery --> Sink["Browser-bound recording sink<br/>assembly and ordering assertions"]
    Sink --> Report["Live audio files, timing, pauses, quality gates"]
```

There are **31 new deterministic tests** plus **11 opt-in live cases**.
The fast suite covers:

- Eleven conversation cases: short answer, tiny opener, long clause-free
  sentence, uneven sentences, clauses, quotes, abbreviations/decimals,
  Markdown/list, numeric date normalization, code-only reply and Unicode.
- One-character, seven-character and whole-answer agent deltas crossed with
  one-byte, 13-byte and large HTTP fragments.
- Authoritative final text differing from incomplete agent deltas; written
  answer stays complete when the spoken-length cap applies.
- Multi-frame segments, caption-before-audio, sequence continuity, complete
  audio reconstruction and exactly one empty terminal audio frame.
- Synthesis failure before/after audio, preserving written text and terminating
  partial audio correctly.
- Event-driven proof that the first segment reaches the UI boundary while
  later model output is held, and cancellation closes the pending stream.
- Independent quality limits: timely supply cannot mask excessive encoded
  silence or cuts inside phrases.

The component suite uses the real speech ASGI app with an injected engine;
it does not exercise Qwen generation, reference splitters or Opus encoding.
ASGITransport buffers responses, so its byte-fragmentation checks are not
streaming latency measurements. The separate event-gated HTTP stream test
checks forwarding concurrency without sleeps. The live suite covers the
running worker/model/encoding path through the same agent/bridge harness.

Neither suite includes a real browser or speaker. The endpoint is the exact
browser-bound protocol frames. Captions matching the fixture prove text
routing, not audible pronunciation or word accuracy. Listening/ASR and real
phone transition timing remain complementary validation.

## Run the fast suite

From the repository root:

```bash
.venv/bin/pytest tests/unit/bridge/test_tts_pipeline.py \
  tests/unit/bridge/test_tts_streaming.py tests/unit/bridge/test_tts_audio.py
```

These tests also run in the normal project suite. No network, GPU, LLM,
ffmpeg, new dependency or timing sleeps are needed.

## Run the real voice model without an LLM

Use the already-running speech service. Installations need existing `ffmpeg`
and `ffprobe` binaries. The shared token is read from `deploy/bridge/.env`,
then root `.env`, then environment overrides; it is not written to artifacts.
Use a fresh artifact directory for each comparison.

```bash
JARVIS_TTS_URL=http://127.0.0.1:8090 \
JARVIS_TTS_ARTIFACTS="$PWD/runs/tts-baseline-new" \
.venv/bin/pytest tests/unit/bridge/test_tts_live.py
```

The mock agent feeds fixture deltas/final text to the production turn path.
There is no gateway connection and no LLM adapter. Cases are sequential; avoid
other speech traffic when comparing latency. A case gets a unique turn ID in
its report to correlate with bridge/service logs. Live tests are marked
`live_tts` and skip unless `JARVIS_TTS_URL` is set.

Each case saves complete `segment-NN.ogg` files, `playback.wav` and `report.json`.
The report records arrival times, durations, first audio, supply gaps, minimal
extra startup reserve, punctuation-free internal boundaries, and detected
silences. Artifact generation happens after arrivals are timestamped. The WAV
starts at the first segment, includes simulated supply waits, and excludes
startup waiting and browser source-switch delay.

By default the live suite checks routing, captions, decodable audio and wire
invariants and records quality metrics. To make smoothness a pass/fail gate:

```bash
JARVIS_TTS_URL=http://127.0.0.1:8090 \
JARVIS_TTS_ARTIFACTS="$PWD/runs/tts-quality-new" \
JARVIS_TTS_MAX_GAP_S=0.5 \
JARVIS_TTS_MAX_MID_PHRASE=0 \
JARVIS_TTS_MAX_SILENCE_S=1 \
.venv/bin/pytest tests/unit/bridge/test_tts_live.py -k 'tiny_opener or unicode'
```

These example limits exposed the bounded policy's defects; they are not
agreed prosody targets. Limits are optional and reported
independently. Artifacts are saved before a quality assertion fails.

## Validation

Checks passed then (1,214 Python tests, 525 browser tests); all 11 live
structural cases passed, and the two smoothness-gated cases failed as
intended. Torch tests were not rerun.
