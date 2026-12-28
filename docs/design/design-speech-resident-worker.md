# Design: resident speech worker

Status: accepted 2026-10-15. Plan: `docs/plans/completed/plan-speech-warm-worker.md`.

## Problem

Every speech request started a fresh interpreter: ~4.5 s of `torch` and
`transformers` imports plus a model load before any GPU work. That made STT
~6.4 s and TTS ~11 s for one short sentence, against ~0.3 s and ~5 s warm, and
renders for cancelled turns still ran to the end.

## Shape

```mermaid
flowchart LR
    Speech["onprem_jarvis.speech<br/>FastAPI, repo .venv, no torch"]
    Engine["ResidentEngine"]
    Worker["worker process<br/>~/voice_models/.venv/bin/python<br/>-m onprem_jarvis.speech_worker<br/>holds .gpu.lock<br/>Qwen FP32 + Whisper FP16"]
    Speech --- Engine
    Engine -->|"stdin/stdout, one JSON object per line"| Worker
```

- **`onprem_jarvis.speech_worker` is its own package**, not part of `onprem_jarvis.speech`,
  because it runs under the voice-models interpreter, which has torch but not
  FastAPI. Importing anything under `onprem_jarvis.speech` would import FastAPI.
  `protocol.py` and `serve.py` are stdlib only and fully tested in the repo
  `.venv`. `models.py`, `predictor.py` and `__main__.py` import torch. They
  are excluded from mypy and coverage and kept thin; `predictor.py` is tested
  in `tests/worker_torch/`. Their correctness is the GPU host's exit test
  plus a parity check against `render_longform_opus.py`.
- **Launch**: `PYTHONPATH=<repo>/src`, `cwd=~/voice_models`. `src/` holds only
  `onprem_jarvis`, so nothing from the repo venv shadows the voice-models packages.
- **Reuse, not copy**: the worker imports `decode_audio`, `gpu_lock` and
  Whisper's `MODEL` from `transcribe_opus.py`, `split_text` and
  `split_synthesis_units` from `render_longform_opus.py`, and Qwen's `MODEL`
  and `wav_to_opus` from `tts_to_opus.py`. It mirrors the renderer's main-loop constants (700-char
  chunks, `min(1024, max(192, 2·len))` tokens, 0.12 s and 0.45 s pauses,
  greedy decoding) because that loop is inside `main()` and cannot be
  imported. `reference/` stays byte-identical.

## Wire protocol

Requests, service to worker:

```json
{"id": 7, "op": "transcribe", "audio_path": "/tmp/jarvis-stt-x/input.mp4", "language": "en"}
{"id": 8, "op": "synthesize", "text_path": ".../reply.txt", "output_path": ".../reply.ogg", "speaker": "Aiden", "instruct": "..."}
{"id": 9, "op": "ping"}
{"id": 8, "op": "cancel"}
```

Replies, worker to service:

```json
{"id": null, "ok": true, "event": "ready", "diagnostics": {"load_seconds": 9.1, "vram_mib": 6360}}
{"id": 7, "ok": true, "text": "turn on the lights", "diagnostics": {"transcription_seconds": 0.31}}
{"id": 8, "ok": false, "error": "cancelled"}
{"id": 9, "ok": false, "error": "failed", "detail": "ValueError"}
{"id": 9, "ok": false, "error": "failed", "detail": "RuntimeError", "fatal": true}
```

Every reply carries `id` and `ok`; `encode_reply` leaves out the rest when it
is unset, so `fatal` appears only when it is true
(`onprem_jarvis.speech_worker.protocol`).

- Text and audio travel as files in `SPEECH_WORK_DIR`, never in argv. The
  transcript travels on the pipe: it is the answer, and the service already
  never logs it.
- The worker writes protocol lines to a duplicate of its original stdout and
  points fd 1 at stderr, so a library `print` cannot corrupt the stream.
- `detail` is an exception *type name*, never a message, so text cannot leak
  into the service log through it.

## Lifetime and locking

- The worker takes `~/voice_models/.gpu.lock` (the reference `gpu_lock`) before
  loading and holds it until it exits. A cold-start script run by hand then
  waits and times out cleanly instead of running out of memory on a card
  that is already 6.4 GiB full.
- So the resident path does **not** use `SerializedSpeechEngine`/`GpuLock`:
  that lock would wait on the worker's flock forever. `ResidentEngine`
  serializes requests itself, one in flight at a time.
- **Preload**: the service starts the worker in the background at startup.
  `/ready` reports a `worker` check that is false until the worker has said
  `ready` and is still alive.
- **Exit**: the worker exits when its stdin closes, so it dies with the
  service, including on `kill -9`.

## Cancellation

The HTTP speech route watches for the client disconnecting. The bridge closes
the connection when a turn is aborted or superseded. Then:

- **Queued** (waiting for the engine): it gives up without reaching the worker.
- **Running**: the engine sends `cancel`. A reader thread in the worker marks
  the id, and synthesis stops at the next synthesis unit and replies
  `cancelled`. The worker stays warm. Killing it
  instead would cost a full reload for the next turn.
- Transcription is not cancellable mid-run. It takes about 0.3 s warm.

## Failure and restart

| Failure | Engine does | Caller sees |
| --- | --- | --- |
| No `ready` within `SPEECH_WORKER_START_TIMEOUT_S` | Kill | `engine_failed` (502) |
| Request past its timeout | Kill; next request restarts it | `engine_timeout` (504) |
| Worker exits (EOF) | Mark dead; next request restarts it | `engine_failed` (502) |
| `failed`, `fatal: true` (CUDA fault) | Kill; never retried in place | `engine_failed` (502) |
| `failed`, `fatal: false` (bad audio) | Keep the worker | `engine_failed` (502) |
| `cancelled` | Keep the worker | `cancelled` (499, client gone) |

## Also in the worker

- **Segments** (sentence playback): `synthesize` with `"segments": "1"` emits
  one `{"id": <request>, "ok": true, "event": "segment", "segment": i, "text":
  ..., "diagnostics": {...}}` line per rendered unit, writing `reply.<i>.ogg`
  beside the output path. The unit's index is a field of its own, not a
  diagnostic. The
  service streams each to the bridge as it arrives
  (`docs/design/design-speech-http-api.md`).
- **Predictor CUDA graph** (`speech_worker/predictor.py`): Qwen's per-frame
  code predictor runs as one captured CUDA graph, with codes identical to
  the original. It was 68% of frame time. The worker reports
  `predictor_graph` in its `ready` diagnostics.
- **Bounded units** (`speech_worker/units.py`): units are re-cut so rendering
  stays ahead of playback (`docs/design/design-speech-synthesis-units.md`).
- **Measured**: load 2.8 s, 6.9 s wall including imports; 5.8 GB reserved at
  start, up to about 6.7 GB after long renders, with occasional allocator
  out-of-memory retries (`docs/onprem-jarvis/review-architecture-2026-10-16.md`, finding 1).
  Transcription takes 0.22-0.26 s; rendering about 0.61 s per second of
  speech.
- **Recordings over 30 s**: Whisper reads 30 s windows, and transformers
  refuses longer input unless asked for long-form decoding, so the worker
  passes `return_timestamps=True` only past 30 s
  (`speech_worker/transcription.py`). A 47 s clip transcribes in 1.96 s. The
  limits are the 25 MiB upload and the bridge's 75 s STT timeout.

## Choosing the engine

`SPEECH_ENGINE=resident` (default) or `cold`. `cold` is the original
script-per-request path, kept as a fallback
(`docs/design/design-speech-gpu-lock.md`).
