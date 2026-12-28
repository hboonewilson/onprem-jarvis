"""The resident speech worker: Whisper and Qwen loaded once, served over a pipe.

Runs under the voice-models interpreter (torch, no FastAPI), started and
supervised by `onprem_jarvis.speech.engine.resident`. So nothing here may import
another `onprem_jarvis` module. `protocol` and `serve` are stdlib only; `models` and
`__main__` import torch. See `docs/design/design-speech-resident-worker.md`.
"""
