# Sentence-preserving TTS: paired policy and buffering comparison

Date: 2026-10-23. Follow-up to
[the continuity baseline](findings-tts-continuity-2026-10-23.md).

Since then: sentence units plus whole-reply buffering became the default
([design](design-preservation-and-buffering.md)). "Bounded" and "current"
below mean the policy before that change.

## Decision

**Sentence preservation with whole-reply buffering is the strongest measured
quality candidate. Sentence preservation with immediate playback is not safe
to adopt on its own:** it produced a 5.08-second supply gap in a stress case.

Across 24 sentence-policy renders, whole-reply playback passed the chosen
comparison gates: zero modeled supply gaps, no punctuation-free generation
boundaries, and no detected silence over 1 second. These gates do not establish
that every sentence sounds natural; listening remains necessary.

## What changed

- `speech_worker/sentences.py` keeps complete sentences. Oversized sentences
  split at clauses around a 220-character target, never at arbitrary words.
- Titles, initials, dotted abbreviations, decimals, numeric dates and closing
  quotes/brackets have regression tests. Ambiguous abbreviations can merge
  sentences rather than break a name or expression.
- Tiny openers join the following thought. A clause-free sentence can exceed
  the target; the existing speech API cap and generation token ceilings remain
  in force. No new unbounded model generation was introduced.
- `ResidentModels.synthesize(..., unit_policy=...)` selects the policy. At
  the time the default was `"bounded"` (reference splitters plus bounded
  units); it is now `"sentences"`.
- Voice, instruction, FP32 precision, greedy sampling, code predictor graph and
  per-unit token-budget formula were held constant. Each request's diagnostics
  identify whether the sentence policy was used.
- The playback analyzer accepts an explicit startup delay. Artifact reports
  compare immediate playback, waits of up to 1 and 2 seconds, and waiting for
  the whole reply. A completed reply releases the wait early.

The 1/2-second scenarios are fixed startup waits, not adaptive duration-aware
queue policies. The whole-reply scenario waits until the last audio record is
ready. Browser decode/source-switch overhead is excluded from every scenario.

## Method and scope

Rendered **12 audio-producing cases × 2 policies × 2 repeats = 48 real-model
renders**, with policy order reversed on the second repeat. Eleven original
conversation fixtures include one code-only case, already tested through the
speech API; it was excluded from GPU rendering. Two extra cases exercise a
long following sentence and an oversized sentence with clauses.

One ResidentModels instance handled both policies in each experiment. The
normal speech service was stopped for exclusive GPU work and automatically
restored afterward. No LLM or gateway was called, no second model competed for
the GPU, and reference scripts were not edited.

The renderer uses each fixture's prepared spoken text. Existing component tests
verify that the real speech API produces exactly that text. It timestamps each
encoded segment at delivery, then transcribes it with the resident Whisper;
transcription happens after all delivery timestamps for the case are captured.

Measured records were replayed with a virtual clock through the existing
scripted-agent, real turn controller, SpeechClient record parser, captions,
binary framing and browser-bound sink. **All 48 replay cases passed.** This
checks the complete wire path while preserving observed model timings without
sleeping. It is not a measurement of live HTTP/network or phone scheduling.

Two repeats reveal reproducible examples, not production latency percentiles.
The first short bounded render included warm-up; its apparent startup difference
should not be treated as a policy speedup. Short/date/Markdown control playback
WAVs are byte-identical between policies in both repeats.

## Results

First audio is median model-side time until the first complete encoded segment,
excluding real agent latency and browser startup. Silence is the longest region
below -35 dB for at least 0.2 s in pitch-preserving 1.25x playback. Leading and
trailing silence are included.

| Case | Bounded first audio | Sentence first audio | Segments before → after | Longest silence before → after, immediate |
| --- | --- | --- | --- | --- |
| Tiny opener | 2.95 s | 4.25 s | 2 → 1 | 0.835 → 0.450 s |
| Long sentence without clauses | 2.67 s | 8.40 s | 4 → 1 | 0.502 → 0.418 s |
| Uneven sentences / tiny opener | 3.08 s | 7.54 s | 4 → 1 | 0.497 → 0.393 s |
| Quoted sentence | 2.81 s | 4.38 s | 2 → 1 | 0.602 → 0.810 s |
| Abbreviations / decimals | 2.42 s | 4.36 s | 2 → 1 | 0.486 → 0.551 s |
| Unicode | 9.39 s | 3.66 s | 2 → 1 | 10.258 → 0.526 s |

The candidate removed all **20 punctuation-free cuts per repeat** across the
12 cases. Bounded Unicode hit its token budget in both repeats; the complete
sentence did not. There were no capped sentence-policy renders in this corpus.
This fixes that reproduced input, not the general class of model runaways.

Not every waveform pause shrank: quoted and abbreviation examples have longer
silences, despite preserving their text boundaries. The metric does not tell us
whether those pauses fit the meaning. That is a listening question.

### Why buffering must be part of the decision

The long-following-sentence fixture starts with a useful full sentence, then a
much longer sentence. Sentence preservation produces two generations:

| Sentence-policy playback | Median first audio | Worst supply gap | Longest silence |
| --- | --- | --- | --- |
| Immediate | 2.59 s | 5.08 s | 5.56 s |
| Wait up to 1 s | 3.59 s | 4.08 s | 4.56 s |
| Wait up to 2 s | 4.59 s | 3.08 s | 3.56 s |
| Wait for whole reply | 10.97 s | 0 | 0.48 s |

For this measured sequence, an offline oracle needs about **5.08 s** extra
startup reserve to remove starvation, starting around 7.67 s. That is not a
prediction available before the later generation finishes. Choosing a fixed
2-second reserve would leave a clearly audible stall.

The oversized clause case is less demanding: immediate sentence-policy
playback has a 0.66 s supply gap; a 1-second startup wait removes it. These cases
show why one arbitrary buffer size is not a general solution.

Whole-reply buffering leaves the current bounded policy's internal cuts and
Unicode silence untouched. The successful combination changes generation
boundaries as well as when playback starts.

### Transcription checks

Every render saves per-segment Whisper transcripts for review. The bounded
tiny-opener transcript reads as separate fragments (`...starting to…` / `Speak.`);
the candidate reads as a continuous sentence. The bounded Unicode transcript
omits `even`; the candidate includes it. These are useful indicators, not proof
of audible word accuracy. For example, the abbreviation candidate transcribes
`a.m.` as `AN`, which needs listening before calling pronunciation correct.
No semantic quality pass is inferred solely from matching segment captions.

## Listening artifacts

Local, ignored files on the GPU host under
`runs/tts-sentence-final-replay-2026-10-23/`, one folder per
`<repeat>-<case>-<policy>` (for example `0-tiny_opener-bounded/` and
`0-tiny_opener-sentences/`). Each holds segment Oggs, transcripts, timing
reports, `playback.wav` and buffered variants such as
`playback-whole_reply.wav`. WAVs start at the first played sample, so they
exclude the startup wait. Aggregate matrix: `summary.json` in that folder.
Measured records: `runs/tts-sentence-comparison-2026-10-23/manifest.json` and
`runs/tts-sentence-timing-2026-10-23/manifest.json`.

## Reproduce without an LLM

Render from the voice-models directory under its interpreter. This command
briefly stops the normal service and restores it on exit; use a fresh output
folder. Run separately for `tts_continuity_timing.json` to include stress cases.

```bash
comparison_repo="$PWD"
(
  trap 'systemctl --user start onprem-jarvis-speech' EXIT
  systemctl --user stop onprem-jarvis-speech
  cd "$HOME/voice_models"
  .venv/bin/python "$comparison_repo/scripts/render-tts-comparison.py" \
    --fixtures "$comparison_repo/tests/fixtures/tts_conversation.json" \
    --out "$comparison_repo/runs/new-sentence-comparison" --repeat 2
)
```

From the repository root, replay and measure all policy output:

```bash
JARVIS_TTS_COMPARISON="$PWD/runs/new-sentence-comparison/manifest.json" \
JARVIS_TTS_ARTIFACTS="$PWD/runs/new-sentence-replay" \
.venv/bin/pytest tests/unit/bridge/test_tts_policy_replay.py

.venv/bin/python scripts/summarize-tts-comparison.py \
  --reports runs/new-sentence-replay --out runs/new-sentence-replay/summary.json
```

To gate sentence-policy whole-reply playback, use the replay command with:

```bash
JARVIS_TTS_COMPARISON="$PWD/runs/new-sentence-comparison/manifest.json" \
JARVIS_TTS_ARTIFACTS="$PWD/runs/new-sentence-gated" \
JARVIS_TTS_PLAYBACK=whole_reply \
JARVIS_TTS_MAX_GAP_S=0 \
JARVIS_TTS_MAX_MID_PHRASE=0 \
JARVIS_TTS_MAX_SILENCE_S=1 \
.venv/bin/pytest tests/unit/bridge/test_tts_policy_replay.py \
  -k 'sentences and not bounded'
```

Selection excludes bounded records even when a fixture name contains
`sentences`. Playback choices are `immediate`, `reserve_1s`, `reserve_2s`,
`whole_reply`. A chosen buffering scenario cannot hide generation-boundary
failures. These limits are explicit experiment gates, not universal prosody
acceptance criteria.

## Verification

Checks passed then (1,250 Python tests, 99.55% coverage; sentence planner and
playback analyzer at 100%; 34 torch tests). 48 paired renders, 48 pipeline
replays and 24 sentence + whole-reply gates passed. The normal speech service
was restored afterwards. Real browser source switching, speaker output and
human judgment of rhythm were outside this simulation.
