#!/usr/bin/env python3
"""Where Qwen synthesis time goes, step by step. Measurement only.

Step 1 of docs/plans/completed/plan-turn-latency-part-1.md named synthesis
rendering the constraint. This answers whether that pipe can carry more:
is each generation step limited by GPU compute, or by per-step overhead the
GPU spends idle? It loads Qwen exactly as the resident worker does (FP32,
sdpa, greedy) and reports, per sentence:

- plain wall time, audio length and ms per 12 Hz frame;
- the split of each frame: talker (28-layer main model) vs the nested
  code-predictor generate (15 more codebooks), and waveform decoding;
- from torch.profiler, how much of the wall time the GPU was busy;
- batch scaling: 1, 2 and 4 sentences in one generate call.

`--predictor-graph` first installs the CUDA-graphed code predictor the worker
uses (`onprem_jarvis.speech_worker.predictor`), for the before/after comparison; its
batch rows then run the original predictor, which serves batches.

The GPU has no room beside the resident worker, so stop it first. Run from
~/voice_models with its interpreter, holding the shared GPU lock:

    systemctl --user stop onprem-jarvis-speech
    cd ~/voice_models && .venv/bin/python <repo>/scripts/profile-synthesis.py [--predictor-graph]
    systemctl --user start onprem-jarvis-speech
"""

from __future__ import annotations

import argparse
import functools
import statistics
import sys
import time
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path.cwd()))  # the reference scripts live in ~/voice_models
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import torch
from qwen_tts import Qwen3TTSModel
from torch.profiler import ProfilerActivity, profile
from transcribe_opus import gpu_lock
from tts_to_opus import MODEL as QWEN_MODEL

from onprem_jarvis.speech_worker.predictor import install_predictor_graph

# Mirrors onprem_jarvis.speech.engine.qwen and onprem_jarvis.speech_worker.models.
INSTRUCTION = "Speak clearly in a calm, friendly tone."
SPEAKER = "Aiden"
CODEC_HZ = 12
SENTENCES = {
    "short": "Paris is the capital of France.",
    "medium": (
        "The sky looks blue because air scatters short blue wavelengths of sunlight "
        "far more than red ones."
    ),
    "long": (
        "A refrigerator pumps a refrigerant through a loop, letting it evaporate inside "
        "the cabinet to absorb heat, then compressing it so it can release that heat "
        "through the coils at the back."
    ),
}
REPEATS = 3
timings: dict[str, list[float]] = defaultdict(list)


def timed(name: str, func: Callable[..., Any]) -> Callable[..., Any]:
    """Wrap `func` so each call's synchronized wall time lands in `timings[name]`."""

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        torch.cuda.synchronize()
        started = time.perf_counter()
        result = func(*args, **kwargs)
        torch.cuda.synchronize()
        timings[name].append(time.perf_counter() - started)
        return result

    return wrapper


def generate(model: Qwen3TTSModel, texts: list[str]) -> tuple[float, float]:
    """(wall seconds, total audio seconds) for one generate call over `texts`."""
    budget = max(192, max(len(t) for t in texts) * 2)
    torch.cuda.synchronize()
    started = time.perf_counter()
    wavs, rate = model.generate_custom_voice(
        text=texts if len(texts) > 1 else texts[0],
        language="English" if len(texts) == 1 else ["English"] * len(texts),
        speaker=SPEAKER if len(texts) == 1 else [SPEAKER] * len(texts),
        instruct=INSTRUCTION if len(texts) == 1 else [INSTRUCTION] * len(texts),
        do_sample=False,
        subtalker_dosample=False,
        max_new_tokens=budget,
    )
    torch.cuda.synchronize()
    return time.perf_counter() - started, sum(len(w) for w in wavs) / rate


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--predictor-graph", action="store_true", help="profile the CUDA-graphed code predictor"
    )
    args = parser.parse_args()
    with gpu_lock(timeout_seconds=30):
        model = Qwen3TTSModel.from_pretrained(
            str(QWEN_MODEL), device_map="cuda:0", dtype=torch.float32, attn_implementation="sdpa"
        )
        print(f"GPU: {torch.cuda.get_device_name(0)}, torch {torch.__version__}")
        if args.predictor_graph:
            print(f"predictor graph: {install_predictor_graph(model.model.talker)}")
        generate(model, [SENTENCES["short"]])  # warm-up

        print("\n## Plain (no instrumentation)\n")
        print("| sentence | chars | wall s | audio s | wall/audio | ms/frame |")
        print("| --- | --- | --- | --- | --- | --- |")
        for label, text in SENTENCES.items():
            runs = [generate(model, [text]) for _ in range(REPEATS)]
            wall = statistics.median(r[0] for r in runs)
            audio = runs[0][1]
            print(
                f"| {label} | {len(text)} | {wall:.2f} | {audio:.2f} | {wall / audio:.2f} "
                f"| {wall / (audio * CODEC_HZ) * 1000:.1f} |"
            )

        inner = model.model
        talker = inner.talker
        talker.forward = timed("talker_step", talker.forward)
        talker.code_predictor.generate = timed("predictor_generate", talker.code_predictor.generate)
        inner.speech_tokenizer.decode = timed("decode", inner.speech_tokenizer.decode)
        print("\n## Split of one sentence (instrumented, synchronized)\n")
        print("| sentence | steps | talker-only ms/step | predictor ms/step | decode s | wall s |")
        print("| --- | --- | --- | --- | --- | --- |")
        for label, text in SENTENCES.items():
            timings.clear()
            wall, _ = generate(model, [text])
            steps = len(timings["talker_step"])
            predictor = sum(timings["predictor_generate"])
            talker_only = sum(timings["talker_step"]) - predictor
            print(
                f"| {label} | {steps} | {talker_only / steps * 1000:.1f} "
                f"| {predictor / max(1, len(timings['predictor_generate'])) * 1000:.1f} "
                f"| {sum(timings['decode']):.2f} | {wall:.2f} |"
            )
        talker.forward = talker.forward.__wrapped__
        talker.code_predictor.generate = talker.code_predictor.generate.__wrapped__
        inner.speech_tokenizer.decode = inner.speech_tokenizer.decode.__wrapped__

        print("\n## GPU busy time (torch.profiler, medium sentence)\n")
        with profile(activities=[ProfilerActivity.CPU, ProfilerActivity.CUDA]) as prof:
            wall, _ = generate(model, [SENTENCES["medium"]])
        events = prof.key_averages()
        # Kernel rows only: operator rows carry the same device time again.
        kernels = [e for e in events if e.device_type.name == "CUDA"]
        gpu_s = sum(e.self_device_time_total for e in kernels) / 1e6
        launches = sum(e.count for e in kernels)
        print(f"wall {wall:.2f} s (profiler on), GPU kernel time {gpu_s:.2f} s")
        print(f"CUDA kernels launched: {launches}")
        print("\nTop GPU kernels:\n")
        print(events.table(sort_by="self_cuda_time_total", row_limit=8, max_name_column_width=60))

        print("\n## Batch scaling (medium sentence repeated)\n")
        print("| batch | wall s | audio s | audio s per wall s | peak GiB |")
        print("| --- | --- | --- | --- | --- |")
        for size in (1, 2, 4):
            torch.cuda.reset_peak_memory_stats()
            wall, audio = generate(model, [SENTENCES["medium"]] * size)
            peak = torch.cuda.max_memory_allocated() / 2**30
            print(f"| {size} | {wall:.2f} | {audio:.2f} | {audio / wall:.2f} | {peak:.2f} |")


if __name__ == "__main__":
    main()
