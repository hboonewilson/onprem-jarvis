# Preservation and whole-reply buffering

Jarvis puts coherent spoken thoughts ahead of the earliest first audio. The
resident speech worker renders whole sentences, and the shared web/Obsidian
player waits until the whole spoken reply has arrived before it starts.
The written answer still streams as before.

This fixes two separate causes of choppiness: cuts between words during
generation, and running out of audio during playback. It does not promise
gapless playback between files, or remove pauses the voice model puts inside
a waveform.

## Why

The old bounded splitter aimed at about 60 characters for the first unit and
80 after, falling back to word boundaries. Real captions came out as
`...before starting to` / `speak so the listener...` and `...at 10` /
`a.m. The result was stable.` Each fragment was a separate model generation,
with less context for its phrasing.

Playing the first segment at once caused a second problem: a long following
sentence could still be rendering when the first one ended. Sentence
preservation alone left a 5.08-second supply gap in the timing stress case;
buffering the same files until the reply was complete removed it.

## Speech generation

`DEFAULT_UNIT_POLICY = "sentences"` in `src/onprem_jarvis/speech_worker/models.py`.
The policy lives in `src/onprem_jarvis/speech_worker/sentences.py`:

- Keep complete sentences, with their closing quotes/brackets.
- Protect titles, initials, dotted abbreviations, decimals and date commas.
- Join a tiny opener to the next thought.
- Split an oversized sentence at clauses around `SENTENCE_TARGET_CHARS`
  (220). A longer sentence with no clauses stays whole rather than being cut
  at a word.
- The spoken-text cap, token budgets, voice, instruction, FP32, greedy
  generation, predictor optimization and Opus encoding are unchanged.

Worker readiness diagnostics report `sentence_units`, `bounded_units` and
`sentence_target_chars`. `unit_policy="bounded"` stays available for
comparisons.

The speech API and bridge still stream each complete encoded unit; there is
no wire change. The cold-engine fallback generates as before, and its audio is
buffered the same way.

## Playback

`web/core/player.js` buffers by default (`bufferUntilComplete = true`) until
the assembler has every contiguous chunk through the final reply frame. A
final frame seen out of order is not enough; earlier chunks must arrive first.

While buffering, no audio plays, no caption is selected and
`web.player.playback.started` is not logged. The client shows the written
answer and its Preparing state. Then the player drains its ordered queue
through the same tap-unlocked audio element at pitch-preserving 1.25×.
`bufferUntilComplete: false` keeps the old immediate mode for tests and
comparisons; normal client wiring uses the default.

Once playback starts it cannot starve. Moving from one Ogg file to the next
still uses `ended`, a new `src` and `play()`, so browser/device transition
latency is still possible.

## Failure, replay and interruption

- A speech failure after some segments still sends the audio-end frame
  before the error, so the partial audio plays.
- A failure before any audio keeps the written answer and plays nothing.
- Replay cannot bypass buffering while a reply is incomplete. Finished
  replies, including autoplay-blocked ones, can be replayed.
- A new turn discards the old queue; stale chunks and final frames cannot
  release old audio.
- `interrupt()` sends `turn.abort` whenever a turn is in flight, including
  after the written answer is complete while synthesis is still running.
- A late rejected `play()` from a stopped reply cannot raise an error on a
  newer turn.
- Volume, mute, iOS tap unlock and pitch-preserving playback are kept.

## Evidence and tradeoff

From the paired comparison
([findings](findings-sentence-tts-comparison-2026-10-23.md)): 12 cases × 2
policies × 2 repeats = 48 real-model renders, no LLM. All 48 measured-record
pipeline replays passed. All 24 sentence-policy renders passed the
whole-reply gates: no supply gaps, no punctuation-free generation boundaries,
no silence over one second.

| Case | Bounded first audio | Sentence first audio | Longest silence before → after |
| --- | --- | --- | --- |
| Tiny opener | 2.95 s | 4.25 s | 0.835 → 0.450 s |
| Long sentence | 2.67 s | 8.40 s | 0.502 → 0.418 s |
| Unicode | 9.39 s | 3.66 s | 10.258 → 0.526 s |
| Quoted sentence | 2.81 s | 4.38 s | 0.602 → 0.810 s |

In the long-following-sentence stress case, immediate sentence playback began
at about 2.59 s and stalled for 5.08 s; waiting for the whole reply began at
about 10.97 s with no gap. A one- or two-second wait did not cover it.

These are model-side arrival and simulated playback times, not
agent-to-phone response times. Silence means below -35 dB for at least 0.2 s,
leading/trailing included. Some pauses grew, and `a.m.` still transcribes
ambiguously: listen before treating the gates as a speech-quality pass.

Whether an earlier, adaptive start is safe is being measured without changing
playback: see [TTS startup shadow](design-tts-startup-shadow.md). Bringing back
word cuts to save startup time would undo this change.

## Tests

- Fast component tests: scripted agent deltas and final text through the real
  turn controller, speech API preparation, record parsing, bridge captions and
  browser-bound frames; only GPU generation is fake
  (`tests/unit/bridge/test_tts_pipeline.py`, `test_tts_streaming.py`,
  `test_tts_audio.py`).
- Sentence planner: `tests/unit/speech_worker/test_sentence_units.py`.
  Worker routing and diagnostics: `tests/worker_torch/test_unit_policy.py`.
- Player buffering, replay, mute/unlock, partial failure, stale turns and late
  `play()` rejection: `tests/unit/web/core/player_buffered.test.mjs`;
  cancellation after final text: `controller*.test.mjs`. Immediate-mode
  assertions in `player.test.mjs` run with `bufferUntilComplete: false`.
- Opt-in live speech: `tests/unit/bridge/test_tts_live.py` with
  `JARVIS_TTS_URL`.
- Paired comparisons: `scripts/render-tts-comparison.py`,
  `tests/unit/bridge/test_tts_policy_replay.py`,
  `scripts/summarize-tts-comparison.py`. The renderer needs the GPU to itself
  (it takes the shared GPU lock); never load a second model beside the
  resident service.

Run the torch suite without touching the service's GPU:

```bash
comparison_repo="$PWD"
(cd "$HOME/voice_models" && CUDA_VISIBLE_DEVICES='' .venv/bin/python -m pytest \
  "$comparison_repo/tests/worker_torch")
```

## Deployment

The GPU host runs this. Keep the speech worker and the shared client in step:
sentence units without whole-reply buffering can stall for seconds. The
Obsidian plug-in bundles `web/core` at build time, so it gets buffering only
from a release after 0.0.14, the last one built before this merged
(2026-10-22). Every release from 0.0.15 (2026-11-12) onwards carries it, so
`clients/obsidian/manifest.json` naming anything later is enough.
Real-phone acceptance (startup wait, phrasing,
interrupting during Preparing, replay, mute/unlock after backgrounding) is
still to do; headless tests cannot check iOS audio.
