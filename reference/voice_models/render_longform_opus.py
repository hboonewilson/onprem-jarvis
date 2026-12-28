#!/usr/bin/env python3
"""Render a plain-text Markdown document as one long Ogg/Opus narration."""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from qwen_tts import Qwen3TTSModel

from tts_to_opus import MODEL, gpu_lock, wav_to_opus


def split_text(text: str, max_chars: int) -> list[str]:
    paragraphs = [re.sub(r"\s+", " ", item).strip() for item in text.splitlines() if item.strip()]
    chunks: list[str] = []
    current = ""

    for paragraph in paragraphs:
        sentences = re.split(r"(?<=[.!?])\s+", paragraph)
        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue
            candidate = f"{current} {sentence}".strip()
            if current and len(candidate) > max_chars:
                chunks.append(current)
                current = sentence
            else:
                current = candidate
        if current:
            chunks.append(current)
            current = ""

    return chunks


def split_synthesis_units(text: str, max_chars: int = 220) -> list[str]:
    """Keep individual generations short enough to avoid runaway repetition."""
    sentences = [item.strip() for item in re.split(r"(?<=[.!?])\s+", text) if item.strip()]
    units: list[str] = []
    for sentence in sentences:
        if len(sentence) <= max_chars:
            units.append(sentence)
            continue
        pieces = [item.strip() for item in re.split(r"(?<=[,;:])\s+", sentence) if item.strip()]
        current = ""
        for piece in pieces:
            candidate = f"{current} {piece}".strip()
            if current and len(candidate) > max_chars:
                units.append(current)
                current = piece
            else:
                current = candidate
        if current:
            units.append(current)
    return units


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--speaker", default="Aiden")
    parser.add_argument("--language", default="English")
    parser.add_argument(
        "--instruct",
        default="Speak clearly in a calm, informative documentary style with natural pacing.",
    )
    parser.add_argument("--max-chars", type=int, default=700)
    parser.add_argument("--max-new-tokens", type=int, default=1024)
    parser.add_argument("--pause-seconds", type=float, default=0.45)
    args = parser.parse_args()

    text = args.input.read_text(encoding="utf-8").strip()
    if not text:
        parser.error("Input document is empty")
    if not MODEL.is_dir():
        parser.error(f"Qwen TTS model directory does not exist: {MODEL}")
    if not torch.cuda.is_available():
        parser.error("CUDA is unavailable")

    chunks = split_text(text, args.max_chars)
    if not chunks:
        parser.error("No speakable text was found")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    parts_dir = args.output.parent / f".{args.output.stem}-parts"
    parts_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = parts_dir / "manifest.json"
    manifest = {
        "speaker": args.speaker,
        "language": args.language,
        "instruct": args.instruct,
        "max_chars": args.max_chars,
        "chunks": chunks,
    }
    if manifest_path.exists() and json.loads(manifest_path.read_text(encoding="utf-8")) != manifest:
        parser.error(f"Existing parts manifest does not match this render: {manifest_path}")
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    started = time.perf_counter()
    print(f"chunks={len(chunks)}", flush=True)

    with gpu_lock(timeout_seconds=600.0):
        model = Qwen3TTSModel.from_pretrained(
            str(MODEL),
            device_map="cuda:0",
            dtype=torch.float32,
            attn_implementation="sdpa",
        )
        print(f"model_load_seconds={time.perf_counter() - started:.3f}", flush=True)

        sample_rate: int | None = None
        for index, chunk in enumerate(chunks, start=1):
            part_path = parts_dir / f"{index:04d}.npy"
            if part_path.exists():
                print(f"chunk={index}/{len(chunks)} status=cached", flush=True)
                continue

            chunk_started = time.perf_counter()
            unit_samples: list[np.ndarray] = []
            for unit in split_synthesis_units(chunk):
                token_limit = min(args.max_new_tokens, max(192, len(unit) * 2))
                wavs, generated_rate = model.generate_custom_voice(
                    text=unit,
                    language=args.language,
                    speaker=args.speaker,
                    instruct=args.instruct,
                    do_sample=False,
                    subtalker_dosample=False,
                    max_new_tokens=token_limit,
                )
                sample_rate = int(generated_rate)
                unit_samples.append(np.asarray(wavs[0], dtype=np.float32))
            sentence_pause = np.zeros(int(sample_rate * 0.12), dtype=np.float32)
            samples = np.concatenate(
                [item for pair in zip(unit_samples, [sentence_pause] * len(unit_samples)) for item in pair][:-1]
            )
            np.save(part_path, samples)
            duration = len(samples) / sample_rate
            print(
                f"chunk={index}/{len(chunks)} status=rendered "
                f"audio_seconds={duration:.3f} generation_seconds={time.perf_counter() - chunk_started:.3f}",
                flush=True,
            )

    if sample_rate is None:
        sample_rate = 24_000

    pause = np.zeros(int(sample_rate * args.pause_seconds), dtype=np.float32)
    parts: list[np.ndarray] = []
    for index in range(1, len(chunks) + 1):
        parts.append(np.load(parts_dir / f"{index:04d}.npy"))
        if index != len(chunks):
            parts.append(pause)
    narration = np.concatenate(parts)

    with tempfile.TemporaryDirectory(prefix=".longform-tts-", dir=args.output.parent) as temp_dir:
        temp_root = Path(temp_dir)
        wav_path = temp_root / "narration.wav"
        opus_path = temp_root / "narration.ogg"
        sf.write(wav_path, narration, sample_rate)
        wav_to_opus(wav_path, opus_path)
        os.replace(opus_path, args.output)

    print(f"audio_duration_seconds={len(narration) / sample_rate:.3f}", flush=True)
    print(f"total_seconds={time.perf_counter() - started:.3f}", flush=True)
    print(f"output={args.output}", flush=True)


if __name__ == "__main__":
    main()
