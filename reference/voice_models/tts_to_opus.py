#!/usr/bin/env python3
"""Generate speech with Qwen3-TTS and encode it as Telegram-compatible Ogg/Opus."""

from __future__ import annotations

import argparse
import fcntl
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import av
import numpy as np
import soundfile as sf
import torch
from av.audio.resampler import AudioResampler
from qwen_tts import Qwen3TTSModel


ROOT = Path(__file__).resolve().parent
MODEL = ROOT / "models" / "Qwen3-TTS-12Hz-0.6B-CustomVoice"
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


def wav_to_opus(wav_path: Path, opus_path: Path) -> None:
    """Encode a WAV file as mono 48 kHz Ogg/Opus, suitable for Telegram voice notes."""
    with av.open(str(wav_path)) as source, av.open(str(opus_path), mode="w", format="ogg") as target:
        output = target.add_stream("libopus", rate=48_000)
        output.layout = "mono"
        output.bit_rate = 32_000
        resampler = AudioResampler(format="fltp", layout="mono", rate=48_000)

        for frame in source.decode(audio=0):
            for converted in resampler.resample(frame):
                for packet in output.encode(converted):
                    target.mux(packet)
        for converted in resampler.resample(None):
            for packet in output.encode(converted):
                target.mux(packet)
        for packet in output.encode(None):
            target.mux(packet)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("text", help="Text to synthesize")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts" / "qwen3_tts_test.ogg")
    parser.add_argument("--speaker", default="Aiden", help="Qwen built-in speaker")
    parser.add_argument("--language", default="English")
    parser.add_argument("--instruct", default="Speak clearly in a calm, friendly tone.")
    parser.add_argument("--quiet", action="store_true", help="Suppress benchmark output.")
    args = parser.parse_args()

    if not args.text.strip():
        parser.error("Text must not be empty")
    if not MODEL.is_dir():
        parser.error(f"Qwen TTS model directory does not exist: {MODEL}")
    if not torch.cuda.is_available():
        parser.error("CUDA is unavailable")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()

    with gpu_lock():
        torch.cuda.reset_peak_memory_stats()
        model = Qwen3TTSModel.from_pretrained(
            str(MODEL),
            device_map="cuda:0",
            # Turing GPUs (such as the RTX 2060 SUPER) do not support BF16, and
            # this model's sampling path can become numerically unstable in FP16.
            dtype=torch.float32,
            attn_implementation="sdpa",
        )
        loaded = time.perf_counter()
        wavs, sample_rate = model.generate_custom_voice(
            text=args.text,
            language=args.language,
            speaker=args.speaker,
            instruct=args.instruct,
            do_sample=False,
            subtalker_dosample=False,
        )
        generated = time.perf_counter()
        peak_vram_gib = torch.cuda.max_memory_allocated() / (1024**3)

    samples = np.asarray(wavs[0], dtype=np.float32)
    with tempfile.TemporaryDirectory(prefix=".qwen-tts-", dir=args.output.parent) as temp_dir:
        temp_root = Path(temp_dir)
        wav_path = temp_root / "speech.wav"
        opus_path = temp_root / "speech.opus"
        sf.write(wav_path, samples, sample_rate)
        wav_to_opus(wav_path, opus_path)
        os.replace(opus_path, args.output)

    duration = len(samples) / sample_rate
    if not args.quiet:
        print(f"model_load_seconds={loaded - started:.3f}")
        print(f"generation_seconds={generated - loaded:.3f}")
        print(f"audio_duration_seconds={duration:.3f}")
        print(f"peak_vram_gib={peak_vram_gib:.3f}")
        print(f"sample_rate={sample_rate}")
        print(f"opus={args.output}")


if __name__ == "__main__":
    main()
