#!/usr/bin/env python3
"""Measure Whisper and Qwen3-TTS co-residency in one CUDA process."""

from __future__ import annotations

import argparse
import gc
import json
import os
import subprocess
import time
from pathlib import Path

import torch
from qwen_tts import Qwen3TTSModel
from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline

from transcribe_opus import decode_audio


ROOT = Path(__file__).resolve().parent
WHISPER_MODEL = ROOT / "models" / "whisper-large-v3-turbo"
QWEN_MODEL = ROOT / "models" / "Qwen3-TTS-12Hz-0.6B-CustomVoice"


def device_used_mib() -> int | None:
    """Return total VRAM used on GPU 0 according to the NVIDIA driver."""
    try:
        output = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=memory.used",
                "--format=csv,noheader,nounits",
                "--id=0",
            ],
            text=True,
        )
        return int(output.strip().splitlines()[0])
    except (OSError, subprocess.CalledProcessError, ValueError, IndexError):
        return None


def snapshot(label: str, started: float) -> dict[str, float | int | str | None]:
    torch.cuda.synchronize()
    return {
        "label": label,
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "allocated_gib": round(torch.cuda.memory_allocated() / 1024**3, 3),
        "reserved_gib": round(torch.cuda.memory_reserved() / 1024**3, 3),
        "max_allocated_gib": round(torch.cuda.max_memory_allocated() / 1024**3, 3),
        "max_reserved_gib": round(torch.cuda.max_memory_reserved() / 1024**3, 3),
        "driver_used_mib": device_used_mib(),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--audio",
        type=Path,
        default=ROOT / "artifacts" / "qwen3_tts_test.ogg",
        help="Opus input used for repeated Whisper inference",
    )
    parser.add_argument("--turns", type=int, default=3)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "artifacts" / "combined_vram_benchmark.json",
    )
    args = parser.parse_args()

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable")

    started = time.perf_counter()
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
    measurements = [snapshot("baseline", started)]

    qwen = Qwen3TTSModel.from_pretrained(
        str(QWEN_MODEL),
        device_map="cuda:0",
        dtype=torch.float32,
        attn_implementation="sdpa",
    )
    measurements.append(snapshot("qwen_loaded", started))

    processor = AutoProcessor.from_pretrained(str(WHISPER_MODEL))
    whisper = AutoModelForSpeechSeq2Seq.from_pretrained(
        str(WHISPER_MODEL),
        dtype=torch.float16,
        low_cpu_mem_usage=True,
        use_safetensors=True,
        attn_implementation="sdpa",
    ).to("cuda:0")
    transcriber = pipeline(
        "automatic-speech-recognition",
        model=whisper,
        tokenizer=processor.tokenizer,
        feature_extractor=processor.feature_extractor,
        dtype=torch.float16,
        device=0,
    )
    measurements.append(snapshot("both_loaded", started))

    audio = decode_audio(args.audio)
    transcripts: list[str] = []
    generated_durations: list[float] = []

    for turn in range(1, args.turns + 1):
        transcription = transcriber(
            {"array": audio, "sampling_rate": 16_000},
            generate_kwargs={"language": "en", "task": "transcribe"},
        )
        transcripts.append(transcription["text"].strip())
        measurements.append(snapshot(f"turn_{turn}_after_whisper", started))

        wavs, sample_rate = qwen.generate_custom_voice(
            text=f"Combined model memory test, turn {turn}.",
            language="English",
            speaker="Aiden",
            instruct="Speak clearly in a calm, friendly tone.",
            do_sample=False,
            subtalker_dosample=False,
        )
        generated_durations.append(round(len(wavs[0]) / sample_rate, 3))
        del wavs
        gc.collect()
        measurements.append(snapshot(f"turn_{turn}_after_qwen", started))

    report = {
        "pid": os.getpid(),
        "gpu": torch.cuda.get_device_name(0),
        "total_vram_gib": round(torch.cuda.get_device_properties(0).total_memory / 1024**3, 3),
        "turns": args.turns,
        "audio": str(args.audio),
        "audio_duration_seconds": round(len(audio) / 16_000, 3),
        "transcripts": transcripts,
        "generated_durations_seconds": generated_durations,
        "measurements": measurements,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
