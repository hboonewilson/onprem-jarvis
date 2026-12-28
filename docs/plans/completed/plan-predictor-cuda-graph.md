# Plan: CUDA-graph Qwen's code predictor

Status: **done** (2026-10-15). Parity passed; synthesis ~2× faster. Parent:
[[plan-turn-latency-part-1]]. Code:
`src/onprem_jarvis/speech_worker/predictor.py`, tests in `tests/worker_torch/`.

## Goal

Each 12 Hz frame spent 66 of ~97 ms in the code predictor's nested
`generate()`, mostly launch overhead. Remove it without changing a single
code: only the predictor's per-frame call, not the talker, decoding or voice.

## What shipped

- **Fixed-shape loop.** The predictor's greedy generate is a 2-token prefill
  then 14 one-token steps, argmax, no processors, no early stop. A static
  cache preallocates K/V for the 17 positions and returns views of exactly the
  length so far, so attention runs on today's shapes.
- **CUDA graph.** The whole 15-step loop is captured once at worker start and
  replayed per frame. One graph per batch size (production captures batch 1).
- **Install.** The loaded model's `code_predictor.generate` is replaced on the
  instance; vendored `qwen_tts` is not edited. Calls the graph cannot serve
  (sampling, uncaptured batch size) go to the original.
- **Failure.** If capture fails, the worker logs a warning and keeps the
  original `generate`. No env switch. `ready` diagnostics carry
  `predictor_graph` (1/0) and the capture time.
- **Gate.** `scripts/check-predictor-parity.py` requires identical codes (all
  16 codebooks, every frame) and waveforms, the known runaway included.

## Result

| Measure | Before | After |
| --- | --- | --- |
| ms per 12 Hz frame | 97.6 | 50.5 |
| Code predictor, ms per frame | 64.5 | 20.9 |
| Talker, ms per frame | 24 | 25 (not touched) |
| Render s per s of audio (live p50) | 1.21 | 0.62 |
| GPU busy, medium sentence | 34% | 64% |
| Synthesis p50 / p90, voice | 7.5 / 14.4 s | 3.9 / 7.6 s |
| TTFA p50 / p90, voice | 10.1 / 17.3 s | 7.6 / 11.2 s |

The talker is now the larger part of each frame.

## Decision log and gotchas

- Exact-length cache views, not a padded static cache, so attention
  reductions run on today's shapes (parity).
- **The graphed predictor must hold its loop.** The graph replays into the
  loop's cache buffers by address; freed buffers were reused by later
  allocations (caught by the GPU tests on a second capture in one process).
- The prompt width comes from the codec embeddings: the real model has no
  projection (`Identity`), which the first parity run exposed.
- CUDA graphs worked, so `torch.compile` was not tried.
- Torch tests need torch and pytest in one interpreter: pytest is installed in
  `~/voice_models/.venv`. GPU tests need onprem-jarvis-speech stopped.
- The worker has no OTel; the graph's state reaches `speech.worker.started`
  through the ready diagnostics.
