# GPU speech: what a user downloads, and under what license

Slice 6 of `docs/plans/completed/plan-open-source.md` offers the Qwen/Whisper GPU
service as an optional backend. **The repository ships none of its models or
model code.** A user downloads all three pieces themselves, so our only duty is
to name each source and its license where they will read it — in
`deploy/speech/GPU-INSTALL.md`, the install document, step 3 — rather than to
redistribute anything.

| Piece | Source | License | Pinned at |
| --- | --- | --- | --- |
| Speech-to-text weights | `openai/whisper-large-v3-turbo` on Hugging Face | MIT | — |
| Text-to-speech weights | `Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice` on Hugging Face | Apache-2.0 | — |
| TTS model code | `qwen-tts` on PyPI | Apache-2.0 | `0.1.1` |

Checked against the model cards and the PyPI page on 2026-11-19. Both Hugging
Face cards state the license in their metadata; the Qwen card adds a citation
request, which is a request and not a condition. Model licenses are edited in
place, so re-read all three before the publish and update the date above.

The Qwen3-TTS technical report also states Apache-2.0 for the whole family,
which agrees with the card.

## What this repository ships instead

Our own code only. `src/onprem_jarvis/speech/` and
`src/onprem_jarvis/speech_worker/` are ours and are MIT with the rest of the
repository. They import `qwen-tts` and `transformers` at runtime; they contain
no copied upstream code.

`reference/voice_models/` is also ours -- the author wrote the four frozen
scripts, confirmed 2026-11-19 -- and it **is published** (decision 6 in the
plan, settled 2026-11-20). It has to be: the default resident worker imports
three of them at runtime. `speech_worker/__main__.py` puts its working
directory on `sys.path`, which is the user's voice-models directory, and
takes `gpu_lock` and `decode_audio` from `transcribe_opus.py`, `MODEL` and
`wav_to_opus` from `tts_to_opus.py`, and `split_text` and
`split_synthesis_units` from `render_longform_opus.py`. So the install
document, `deploy/speech/GPU-INSTALL.md`, tells the reader to copy all four
scripts into that directory, and
`sha256sum -c SHA256SUMS` is how they check the copy.

MIT covers them with the rest of the repository. They contain no upstream
code: every import is a pip package or another of the four.

`reference/voice_models/requirements-reference.txt` records the versions the
working environment used, and is where the `0.1.1` pin above comes from.

## Sources

- https://huggingface.co/openai/whisper-large-v3-turbo
- https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice
- https://pypi.org/project/qwen-tts/
- https://github.com/QwenLM/Qwen3-TTS
