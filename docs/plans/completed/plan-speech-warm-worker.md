# Plan: resident speech worker

Status: **done** (2026-10-15). Design:
`docs/design/design-speech-resident-worker.md`.

## Goal

Slice 1 on the GPU host measured each request about 5 s over budget: every request
started a fresh interpreter. Importing torch and transformers alone took
4.5 s; transcription took 6.4 s wall and a 45-character synthesis 11 s, both
through the scripts directly. Keep Whisper and Qwen resident in one
long-lived process instead.

## What shipped

```mermaid
flowchart LR
    Speech["onprem_jarvis.speech<br/>FastAPI, repo .venv"]
    Engine["ResidentEngine"]
    Worker["onprem_jarvis.speech_worker<br/>~/voice_models/.venv/bin/python<br/>Whisper fp16 + Qwen fp32, loaded once"]
    Speech --- Engine
    Engine -->|"stdin/stdout JSON lines"| Worker
```

- The worker loads both models as `combined_vram_benchmark.py` does (Qwen
  first, FP32, sdpa; Whisper FP16) and imports the reference functions
  (`decode_audio`, `split_synthesis_units`, `wav_to_opus`) rather than copying
  them.
- It takes `~/voice_models/.gpu.lock` at start and holds it for life.
- `ResidentEngine` implements `SpeechEngine`, so `api` did not change.
  `SPEECH_ENGINE=resident` is the default; `cold` remains as a fallback.
- Cancellation is per synthesis unit; a timeout or CUDA fault kills and
  restarts the worker.

Measured through HTTP: transcription 6.4 s → **0.26 s**; 67-character
synthesis 11 s → **6.6 s**; start to ready ~6 s; 6,550 MiB held. Output is
sample-identical to `render_longform_opus.py`.

## Decision log

- **Option A, both models resident** (user, 2026-10-15). The user confirmed
  Telegram speech jobs will not compete for this GPU. Rejected: Qwen loaded
  per turn (a load/unload lifecycle for memory nothing needs), and a warm
  process with cold models (still ~2 s of loads per call).
- **The worker is its own package, `onprem_jarvis.speech_worker`.** Importing
  anything under `onprem_jarvis.speech` imports FastAPI, which the voice-models
  interpreter lacks. Its stdlib half (`protocol`, `serve`) is tested; the
  torch half is outside mypy and coverage (a tech-debt row).
- **No `GpuLock` on the resident path.** The worker holds the lock for life,
  so a per-request flock in the service would wait forever. `ResidentEngine`
  serializes requests itself.
- **No `ping` for readiness.** The engine tracks the worker's `ready` event
  and stdout EOF, so `/ready` never blocks behind a render.
- **Cancel between units**, not by killing the worker: a cancelled turn costs
  at most one unit and the next turn stays warm. Transcription is not
  cancellable (0.26 s).
- **Preload at start**, from the app's lifespan hook, so tests that only build
  the app never spawn a process.

## Gotchas

- `/ready` once reported true before the models had loaded; fixed test-first.
- `python3 -m venv` fails on the GPU host (Ubuntu 26.04, Python 3.14) without the
  `python3.14-venv` package; the venv was built with `uv venv`.
- `speech.gpu_lock.acquired` logs at DEBUG; it matters only for
  `SPEECH_ENGINE=cold`.
- The 6.6 s matches slice 0's warm fit (1.33 s + 0.0773 s/char); the earlier
  ~20% overrun was cold-start cost.
