# Decision: how the speech service serializes the GPU

The two layers below are the **cold** engine's (`SPEECH_ENGINE=cold`). The
default resident worker holds the same file lock for its whole life instead
and does not use `GpuLock` (`docs/design/design-speech-resident-worker.md`).
The trap applies to both.

## Context

One 8 GB consumer GPU is shared with the host's other speech jobs. Those
jobs run the reference scripts, and each script serializes itself with
`fcntl.flock` on `$ROOT/.gpu.lock`, where `$ROOT` is **the script's own
directory**. The spec and `ARCHITECTURE.md` §4 require this service to use that
existing lock, `~/voice_models/.gpu.lock`, and never a second one.

## The trap

The obvious implementation, "the service `flock`s the lock, then runs the
script", **deadlocks**. A `flock` lock belongs to an *open file description*.
The child script opens `.gpu.lock` itself, gets a new description, and blocks
on the lock its own parent holds. It polls every 100 ms until its 150 s (TTS
renderer: 600 s) timeout, then fails. Passing the fd down does not help,
because the script never uses an inherited fd.

## Decision

Two layers, each doing one job:

1. **Cross-process, against the host's other speech jobs: the scripts' own
   `flock`.** The service runs the *live* scripts from `~/voice_models/` with
   that directory as `cwd`, so they resolve exactly the lock those jobs
   use. `SpeechConfig` derives the lock path from the voice-models directory
   and offers no separate setting, so it cannot be pointed elsewhere. The
   resolved path is logged in `speech.service.starting` for the operator to
   confirm.
2. **In-process: `GpuLock`, a `threading.Lock` with a wait budget.**
   `SerializedSpeechEngine` holds it around every transcription and synthesis.
   Concurrent HTTP requests queue here, one script at a time, and fail fast
   with 503 `gpu_busy` after `SPEECH_GPU_WAIT_S` rather than spawning a pile
   of processes that each decode audio and then spin on the file lock.

The service must run as **one process** (no uvicorn `--workers`), or layer 2
stops serializing between workers. Layer 1 would still prevent an OOM, but
requests would then time out inside scripts rather than fail fast.

## Consequences

- No new lock file, and nothing to keep in sync with those jobs.
- Never add an outer `flock` anywhere: shell wrappers, `ExecStartPre`, a
  sidecar. It would recreate the deadlock.
- A request's wall time includes any wait on another job holding the lock.
  That counts against the script timeout (`SPEECH_STT_TIMEOUT_S`,
  `SPEECH_TTS_TIMEOUT_S`), not the in-process `SPEECH_GPU_WAIT_S`.
