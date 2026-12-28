#!/usr/bin/env python3
"""Parity gate: the CUDA-graphed code predictor must not change a single code.

Renders a fixed sentence set twice in one process, exactly as the resident
worker renders a unit (FP32, sdpa, greedy, the same speaker, instruction and
token budget): first with Qwen's own nested `generate()`, then with
`install_predictor_graph` in place. Every sentence's codes (all 16 codebooks,
every frame) and its waveform must be identical. Exit status 1 if any differ:
the voice would change, so stop (docs/plans/completed/plan-predictor-cuda-graph.md).

The GPU has no room beside the resident worker, so stop it first:

    systemctl --user stop onprem-jarvis-speech
    cd ~/voice_models && .venv/bin/python <repo>/scripts/check-predictor-parity.py
    systemctl --user start onprem-jarvis-speech
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path.cwd()))  # the reference scripts live in ~/voice_models
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import numpy as np
import torch
from qwen_tts import Qwen3TTSModel
from transcribe_opus import gpu_lock
from tts_to_opus import MODEL as QWEN_MODEL

from onprem_jarvis.speech_worker.models import LANGUAGE, token_budget
from onprem_jarvis.speech_worker.predictor import install_predictor_graph

# Mirrors onprem_jarvis.speech.engine.qwen (not importable here: it needs FastAPI).
INSTRUCTION = "Speak clearly in a calm, friendly tone."
SPEAKER = "Aiden"
SENTENCES = (
    "The review was October 15, 2026.",  # the known runaway (docs/tech-debt.md)
    "Paris is the capital of France.",
    "The sky looks blue because air scatters short blue wavelengths of sunlight "
    "far more than red ones.",
    "A refrigerator pumps a refrigerant through a loop, letting it evaporate inside the "
    "cabinet to absorb heat, then compressing it so it can release that heat through the "
    "coils at the back.",
    "Hi.",
    "It's 7:45 a.m., and the meeting's in room 12B, so don't be late!",
    "Do you want me to remind you tomorrow?",
)

Render = tuple[torch.Tensor, np.ndarray, float]


def render(model: Qwen3TTSModel, text: str) -> Render:
    """(codes [frames, 16] on CPU, waveform, seconds) for one unit, as the worker renders it."""
    tokenizer = model.model.speech_tokenizer
    seen: list[torch.Tensor] = []
    original = tokenizer.decode

    def recording(encoded: Any) -> Any:
        seen.append(encoded[0]["audio_codes"].detach().cpu().clone())
        return original(encoded)

    tokenizer.decode = recording
    try:
        torch.cuda.synchronize()
        started = time.perf_counter()
        wavs, _ = model.generate_custom_voice(
            text=text,
            language=LANGUAGE,
            speaker=SPEAKER,
            instruct=INSTRUCTION,
            do_sample=False,
            subtalker_dosample=False,
            max_new_tokens=token_budget(text),
        )
        torch.cuda.synchronize()
        seconds = time.perf_counter() - started
    finally:
        tokenizer.decode = original
    return seen[0], np.asarray(wavs[0], dtype=np.float32), seconds


def first_difference(before: torch.Tensor, after: torch.Tensor) -> str:
    """Where two code sequences first part, for the report."""
    if before.shape != after.shape:
        return f"shape {tuple(before.shape)} vs {tuple(after.shape)}"
    frame = int((before != after).any(dim=-1).nonzero()[0])
    return f"frame {frame}: {before[frame].tolist()} vs {after[frame].tolist()}"


def main() -> int:
    with gpu_lock(timeout_seconds=30):
        model = Qwen3TTSModel.from_pretrained(
            str(QWEN_MODEL), device_map="cuda:0", dtype=torch.float32, attn_implementation="sdpa"
        )
        render(model, "Warm up.")
        before = [render(model, text) for text in SENTENCES]
        diagnostics = install_predictor_graph(model.model.talker)
        print(f"install: {diagnostics}")
        if diagnostics["predictor_graph"] != 1.0:
            print("FAIL: the graph was not captured; see the warning above.")
            return 1
        after = [render(model, text) for text in SENTENCES]

    print("\n| sentence | frames | codes identical | waveform identical | s before | s after |")
    print("| --- | --- | --- | --- | --- | --- |")
    failures = []
    for text, (codes0, wav0, s0), (codes1, wav1, s1) in zip(SENTENCES, before, after, strict=True):
        same_codes = torch.equal(codes0, codes1)
        same_wav = wav0.shape == wav1.shape and np.array_equal(wav0, wav1)
        print(
            f"| {text[:40]} | {codes0.shape[0]} | {same_codes} | {same_wav} | {s0:.2f} | {s1:.2f} |"
        )
        if not same_codes:
            failures.append(f"{text!r}: {first_difference(codes0, codes1)}")
        elif not same_wav:
            failures.append(f"{text!r}: same codes but a different waveform")
    if failures:
        print("\nFAIL: the graphed predictor changes the output.")
        print("\n".join(failures))
        return 1
    print("\nPASS: identical codes and waveforms for every sentence.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
