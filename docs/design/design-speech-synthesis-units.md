# Decision: TTS runs `render_longform_opus.py`, not `tts_to_opus.py`

This governs the **cold** engine (`SPEECH_ENGINE=cold`), now a fallback only.
The default resident engine is at the end.

## Context

The spec requires reusing `split_synthesis_units()` and its constants
verbatim: 220-char units, sentence split with a comma fallback, a per-unit
token ceiling of `min(1024, max(192, len(unit) * 2))`, and 0.12 s pauses. They
were found empirically against Qwen's runaway-repetition failure.

The spec also says `engine/qwen.py` "wraps `tts_to_opus.py`". But `tts_to_opus.py`
synthesizes its whole input in one generation and accepts no
`max_new_tokens`, so it **cannot** apply the token ceiling. Wrapping it would
satisfy one sentence of the spec and break the non-negotiable one.

## Decision

`QwenEngine` shells out to `render_longform_opus.py`, which:

- imports `MODEL`, `gpu_lock` and `wav_to_opus` from `tts_to_opus.py`, so the
  model, the lock file and the mono 48 kHz 32 kbps Ogg/Opus encoder are the same;
- loads Qwen FP32 and generates with `do_sample=False` and
  `subtalker_dosample=False`;
- runs `split_synthesis_units()` itself, with the token ceiling and the 0.12 s
  pauses.

Running the reference function unchanged is the most verbatim reuse
possible. A port into `src/` would be a copy that can drift.

Rules that keep it that way, enforced by tests in
`tests/unit/speech/engine/test_qwen.py`:

- Never pass `--max-new-tokens`, `--max-chars` or `--pause-seconds`. Their
  defaults are the proven constants.
- Always pass `--instruct "Speak clearly in a calm, friendly tone."`
  (`tts_to_opus.py`'s default). The renderer's own default asks for a
  documentary narration style.
- Text goes through a temp file, never argv: argv is visible in `ps`.

## Consequences

- A 200-char reply is one renderer chunk (`--max-chars` is 700), split into
  sentence units, rendered into one whole file: no streaming.
- The renderer's resumable-parts cache (`.<stem>-parts/`) lands in the
  per-request temp directory and is deleted with it.

## The resident path

The default **resident** engine renders in its own loop
(`speech_worker/models.py`). Its unit policy is `DEFAULT_UNIT_POLICY`:

- **`sentences`, the default** (`speech_worker/sentences.py:sentence_units`).
  Whole sentences, closing quotes and brackets kept; titles, initials, dotted
  abbreviations, decimals and dates are not split. A sentence over 220
  characters splits only at clause punctuation, never at a bare word, so a
  clause-free sentence renders as one longer unit. A first unit under 40
  characters joins the next. 0.12 s pause between units, none after the last.
- **`bounded`, for comparison** (`unit_policy="bounded"`): the reference
  `split_text` and `split_synthesis_units`, `paused_units` (0.12 s / 0.45 s),
  then `bounded_units` — first unit at most 60 characters, later units at most
  1.05 x the queued audio, floored at 24 characters and capped at 80, cutting
  at a word when no clause fits.
  It started audio sooner but cut phrases mid-thought (10 of 12 boundaries in
  the 2026-10-23 corpus). `ramp_units`, the policy before it, stays in
  `units.py` as an older baseline.

Either way each unit renders with the reference token ceiling, is encoded with
the reference `wav_to_opus`, and is streamed to the bridge as soon as it is
done (`POST /v1/audio/speech/segments`). Worker diagnostics report the policy.

Sentence units pair with whole-reply buffering in the player: alone, a short
sentence followed by a long one stalled playback for 5 s. The decision,
trade-offs and measurements:
`docs/onprem-jarvis/design-preservation-and-buffering.md`.
