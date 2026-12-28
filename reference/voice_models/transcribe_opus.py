#!/usr/bin/env python3
"""Transcribe Telegram-compatible Ogg/Opus audio with Whisper large-v3-turbo."""

from __future__ import annotations

import argparse
import fcntl
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import av
import numpy as np
import torch
from av.audio.resampler import AudioResampler
from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline


ROOT = Path(__file__).resolve().parent
MODEL = ROOT / "models" / "whisper-large-v3-turbo"
GPU_LOCK = ROOT / ".gpu.lock"


@contextmanager
def gpu_lock(timeout_seconds: float = 150.0):
    """Serialize local speech-model GPU work across separate processes."""
    GPU_LOCK.touch(exist_ok=True)
    with GPU_LOCK.open("r+") as lock_file:
        deadline = time.monotonic() + timeout_seconds
        while True:
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Timed out waiting for the local speech GPU lock")
                time.sleep(0.1)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def decode_audio(path: Path) -> np.ndarray:
    """Decode arbitrary audio, including Ogg/Opus, to mono 16 kHz float32."""
    chunks: list[np.ndarray] = []
    resampler = AudioResampler(format="flt", layout="mono", rate=16_000)
    with av.open(str(path)) as source:
        for frame in source.decode(audio=0):
            for converted in resampler.resample(frame):
                chunks.append(converted.to_ndarray().reshape(-1).astype(np.float32, copy=False))
        for converted in resampler.resample(None):
            chunks.append(converted.to_ndarray().reshape(-1).astype(np.float32, copy=False))
    if not chunks:
        raise ValueError(f"No audio decoded from {path}")
    return np.concatenate(chunks)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("audio", type=Path)
    parser.add_argument("--language", default="en")
    parser.add_argument(
        "--plain",
        action="store_true",
        help="Print only the transcript to stdout; send timing diagnostics to stderr.",
    )
    args = parser.parse_args()

    if not args.audio.is_file():
        parser.error(f"Audio file does not exist: {args.audio}")
    if not MODEL.is_dir():
        parser.error(f"Whisper model directory does not exist: {MODEL}")
    if not torch.cuda.is_available():
        parser.error("CUDA is unavailable")

    started = time.perf_counter()
    audio = decode_audio(args.audio)
    decoded = time.perf_counter()

    with gpu_lock():
        torch.cuda.reset_peak_memory_stats()
        processor = AutoProcessor.from_pretrained(str(MODEL))
        model = AutoModelForSpeechSeq2Seq.from_pretrained(
            str(MODEL),
            dtype=torch.float16,
            low_cpu_mem_usage=True,
            use_safetensors=True,
            attn_implementation="sdpa",
        ).to("cuda:0")
        transcriber = pipeline(
            "automatic-speech-recognition",
            model=model,
            tokenizer=processor.tokenizer,
            feature_extractor=processor.feature_extractor,
            dtype=torch.float16,
            device=0,
        )
        loaded = time.perf_counter()
        result = transcriber(
            {"array": audio, "sampling_rate": 16_000},
            generate_kwargs={"language": args.language, "task": "transcribe"},
        )
        finished = time.perf_counter()
        peak_vram_gib = torch.cuda.max_memory_allocated() / (1024**3)

    transcript = result["text"].strip()
    diagnostics = (
        f"decode_seconds={decoded - started:.3f}\n"
        f"model_load_seconds={loaded - decoded:.3f}\n"
        f"transcription_seconds={finished - loaded:.3f}\n"
        f"audio_duration_seconds={len(audio) / 16_000:.3f}\n"
        f"peak_vram_gib={peak_vram_gib:.3f}"
    )
    if args.plain:
        print(diagnostics, file=sys.stderr)
        print(transcript)
    else:
        print(diagnostics)
        print(f"text={transcript}")


if __name__ == "__main__":
    main()
