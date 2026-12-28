#!/usr/bin/env python3
"""Parity gate: does a sentence rendered in a batch get the codes it gets alone?

Batching a reply's sentences into one Qwen call left-pads the shorter ones
and changes the matrix shapes, either of which can change greedy output. The
voice must not change without the user's ear, so this runs before any speed
work (docs/plans/completed/plan-turn-latency-part-1.md, finding 3).

Renders each sentence alone, as the resident worker does (FP32, sdpa, greedy,
the same speaker and instruction, its own token budget), then in batches:

- the same sentence repeated (no padding: isolates the batch shape);
- mixed sentences of different lengths (padding: what a real reply does).

A batch shares one `max_new_tokens`, the largest of its sentences' budgets,
so a sentence that runs to its own budget alone may run longer in a batch;
those are compared over the solo length and flagged. The solo renders use
Qwen's own path, the codes production gets today. `--predictor-graph` then
installs the CUDA-graphed predictor for batches 1-4 before the batched
renders, and times solo renders with it too, for a like-for-like speed
comparison. Exit status 1 if any codes differ.

The GPU has no room beside the resident worker, so stop it first:

    systemctl --user stop onprem-jarvis-speech
    cd ~/voice_models && .venv/bin/python <repo>/scripts/check-batch-parity.py [--predictor-graph]
    systemctl --user start onprem-jarvis-speech
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path.cwd()))  # the reference scripts live in ~/voice_models
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import torch
from qwen_tts import Qwen3TTSModel
from transcribe_opus import gpu_lock
from tts_to_opus import MODEL as QWEN_MODEL

from onprem_jarvis.speech_worker.models import LANGUAGE, token_budget
from onprem_jarvis.speech_worker.predictor import install_predictor_graph

# Mirrors onprem_jarvis.speech.engine.qwen (not importable here: it needs FastAPI).
INSTRUCTION = "Speak clearly in a calm, friendly tone."
SPEAKER = "Aiden"
# The predictor-parity set, so the two gates speak about the same sentences.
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
# Indexes into SENTENCES. Repeats have no padding; mixes pad like a real reply.
BATCHES = (
    ("repeat x2", (1, 1)),
    ("repeat x4", (1, 1, 1, 1)),
    ("mix x2", (1, 6)),
    ("mix x3", (2, 5, 6)),
    ("mix x4", (2, 1, 4, 6)),
    ("mix x4 long", (3, 2, 5, 1)),
    ("mix x2 runaway", (0, 1)),
)
GRAPH_BATCHES = (1, 2, 3, 4)


def render(model: Qwen3TTSModel, texts: list[str]) -> tuple[list[torch.Tensor], float, float]:
    """Each text's codes [frames, 16] on CPU from one generate call, its seconds and peak GiB."""
    tokenizer = model.model.speech_tokenizer
    seen: list[torch.Tensor] = []
    original = tokenizer.decode

    def recording(encoded: Any) -> Any:
        seen.extend(item["audio_codes"].detach().cpu().clone() for item in encoded)
        return original(encoded)

    tokenizer.decode = recording
    try:
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
        started = time.perf_counter()
        model.generate_custom_voice(
            text=texts,
            language=LANGUAGE,
            speaker=SPEAKER,
            instruct=INSTRUCTION,
            do_sample=False,
            subtalker_dosample=False,
            max_new_tokens=max(token_budget(text) for text in texts),
        )
        torch.cuda.synchronize()
        seconds = time.perf_counter() - started
    finally:
        tokenizer.decode = original
    return seen, seconds, torch.cuda.max_memory_allocated() / 2**30


def compare(solo: torch.Tensor, batched: torch.Tensor, budget: int) -> str:
    """'identical', or where the batched codes first part from the solo ones."""
    if solo.shape[0] >= budget and batched.shape[0] > solo.shape[0]:
        # Ran to its own budget alone; the batch's larger budget let it go on.
        prefix = batched[: solo.shape[0]]
        return (
            "identical to its budget (ran on)"
            if torch.equal(solo, prefix)
            else (first_difference(solo, prefix))
        )
    if torch.equal(solo, batched):
        return "identical"
    return first_difference(solo, batched)


def first_difference(solo: torch.Tensor, batched: torch.Tensor) -> str:
    frames = min(solo.shape[0], batched.shape[0])
    differs = (solo[:frames] != batched[:frames]).any(dim=-1).nonzero()
    where = f"frame {int(differs[0])}" if len(differs) else f"after frame {frames}"
    return f"differs at {where} ({solo.shape[0]} vs {batched.shape[0]} frames)"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--predictor-graph", action="store_true")
    graph = parser.parse_args().predictor_graph
    with gpu_lock(timeout_seconds=30):
        model = Qwen3TTSModel.from_pretrained(
            str(QWEN_MODEL), device_map="cuda:0", dtype=torch.float32, attn_implementation="sdpa"
        )
        render(model, ["Warm up."])
        solo = [render(model, [text]) for text in SENTENCES]
        if graph:
            diagnostics = install_predictor_graph(model.model.talker, batches=GRAPH_BATCHES)
            print(f"install: {diagnostics}")
            if diagnostics["predictor_graph"] != 1.0:
                print("FAIL: the graphs were not captured; see the warning above.")
                return 1
            timed = [render(model, [text]) for text in SENTENCES]
        batched = [
            (label, picks, render(model, [SENTENCES[i] for i in picks])) for label, picks in BATCHES
        ]
    # Speeds compare like with like: solo with the graph when the batches had it.
    solo_s = [run[1] for run in (timed if graph else solo)]

    print(f"\n## Alone ({'graph' if graph else 'no graph'} for s)\n")
    print("| # | sentence | frames | budget | s | peak GiB |")
    print("| --- | --- | --- | --- | --- | --- |")
    for index, (text, (codes, _, peak)) in enumerate(zip(SENTENCES, solo, strict=True)):
        print(
            f"| {index} | {text[:40]} | {codes[0].shape[0]} "
            f"| {token_budget(text)} | {solo_s[index]:.2f} | {peak:.2f} |"
        )

    print(f"\n## In a batch ({'graph' if graph else 'no graph'})\n")
    print(
        "| batch | # | frames alone | frames batched | result | batch s | solo s summed "
        "| peak GiB |"
    )
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
    differ = 0
    for label, picks, (codes, seconds, peak) in batched:
        summed = sum(solo_s[i] for i in picks)
        for slot, index in enumerate(picks):
            alone = solo[index][0][0]
            result = compare(alone, codes[slot], token_budget(SENTENCES[index]))
            differ += not result.startswith("identical")
            print(
                f"| {label} | {index} | {alone.shape[0]} | {codes[slot].shape[0]} | {result} "
                f"| {seconds:.2f} | {summed:.2f} | {peak:.2f} |"
            )

    if differ:
        print(f"\nFAIL: {differ} batched sentence(s) get different codes from rendering alone.")
        return 1
    print("\nPASS: every batched sentence gets the codes it gets alone.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
