"""Whisper and Qwen held resident on the GPU.

Imports torch, so it runs only under the voice-models interpreter and is
excluded from mypy and coverage. Keep it thin: the loading code matches
`combined_vram_benchmark.py`, and the per-request code calls the reference
scripts' own functions. Its correctness check is the GPU host exit test plus a
parity render against `render_longform_opus.py`.

Sentence-preserving units are the default on this experiment branch. The old
bounded splitter remains available as `unit_policy="bounded"` for comparisons.
"""

from __future__ import annotations

import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Final, Literal

import numpy as np
import soundfile as sf
import torch
from qwen_tts import Qwen3TTSModel
from render_longform_opus import split_synthesis_units, split_text
from transcribe_opus import MODEL as WHISPER_MODEL
from transcribe_opus import decode_audio
from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline
from tts_to_opus import MODEL as QWEN_MODEL
from tts_to_opus import wav_to_opus

from onprem_jarvis.speech_worker.predictor import install_predictor_graph
from onprem_jarvis.speech_worker.protocol import segment_path
from onprem_jarvis.speech_worker.sentences import SENTENCE_TARGET_CHARS, sentence_units
from onprem_jarvis.speech_worker.serve import Cancelled, SegmentSink
from onprem_jarvis.speech_worker.transcription import long_form_kwargs
from onprem_jarvis.speech_worker.units import (
    bounded_units,
    paused_units,
)

# render_longform_opus.main()'s constants, mirrored because main() cannot be
# imported. Change them only together with the reference script.
CHUNK_CHARS: Final = 700
MAX_NEW_TOKENS: Final = 1024
MIN_NEW_TOKENS: Final = 192
#: Qwen3-TTS-12Hz emits 12 codec tokens per second of audio.
CODEC_HZ: Final = 12
#: Share of the token budget past which a unit counts as a runaway.
RUNAWAY_SHARE: Final = 0.9
LANGUAGE: Final = "English"
FALLBACK_SAMPLE_RATE: Final = 24_000
WHISPER_RATE: Final = 16_000
MIB: Final = 1024 * 1024

UnitPolicy = Literal["bounded", "sentences"]
DEFAULT_UNIT_POLICY: Final[UnitPolicy] = "sentences"


class ResidentModels:
    """Loads Qwen (FP32) then Whisper (FP16) once, as the VRAM benchmark did.

    Qwen's code predictor is then captured as a CUDA graph (`predictor.py`);
    its codes are identical to the nested `generate()` it replaces.
    """

    def __init__(self) -> None:
        started = time.perf_counter()
        self._qwen = Qwen3TTSModel.from_pretrained(
            str(QWEN_MODEL), device_map="cuda:0", dtype=torch.float32, attn_implementation="sdpa"
        )
        self._predictor = install_predictor_graph(self._qwen.model.talker)
        processor = AutoProcessor.from_pretrained(str(WHISPER_MODEL))
        whisper = AutoModelForSpeechSeq2Seq.from_pretrained(
            str(WHISPER_MODEL),
            dtype=torch.float16,
            low_cpu_mem_usage=True,
            use_safetensors=True,
            attn_implementation="sdpa",
        ).to("cuda:0")
        self._transcriber = pipeline(
            "automatic-speech-recognition",
            model=whisper,
            tokenizer=processor.tokenizer,
            feature_extractor=processor.feature_extractor,
            dtype=torch.float16,
            device=0,
        )
        self.load_seconds = time.perf_counter() - started

    def transcribe(self, audio_path: Path, language: str) -> tuple[str, dict[str, float]]:
        started = time.perf_counter()
        audio = decode_audio(audio_path)
        decoded = time.perf_counter()
        result = self._transcriber(
            {"array": audio, "sampling_rate": WHISPER_RATE},
            generate_kwargs={"language": language, "task": "transcribe"},
            **long_form_kwargs(len(audio), WHISPER_RATE),
        )
        return result["text"].strip(), {
            "decode_seconds": decoded - started,
            "transcription_seconds": time.perf_counter() - decoded,
            "audio_duration_seconds": len(audio) / WHISPER_RATE,
        }

    def synthesize(
        self,
        text: str,
        output_path: Path,
        speaker: str,
        instruct: str,
        cancelled: Callable[[], bool],
        on_segment: SegmentSink | None = None,
        *,
        unit_policy: UnitPolicy = DEFAULT_UNIT_POLICY,
    ) -> dict[str, float]:
        """Render complete thoughts by default; allow an explicit bounded comparison."""
        started = time.perf_counter()
        units = _synthesis_units(text, unit_policy)
        if not units:
            raise ValueError("No speakable text was found")
        stats = _UnitStats()
        pieces: list[np.ndarray] = []
        rate = FALLBACK_SAMPLE_RATE
        encode_seconds = 0.0
        for index, (unit, pause_s) in enumerate(units):
            if cancelled():
                raise Cancelled
            samples, rate = self._render_unit(unit, speaker, instruct, stats)
            piece = np.concatenate([samples, np.zeros(int(rate * pause_s), dtype=np.float32)])
            if on_segment is None:
                pieces.append(piece)
                continue
            encode_seconds += _encode(piece, rate, segment_path(output_path, index))
            on_segment(index, unit, {"audio_duration_seconds": len(piece) / rate, **stats.last})
        if on_segment is None:
            encode_seconds = _encode(np.concatenate(pieces), rate, output_path)
        return {
            "synthesis_seconds": time.perf_counter() - started,
            "render_seconds": stats.render_seconds,
            "encode_seconds": encode_seconds,
            "slowest_unit_seconds": stats.slowest,
            "audio_duration_seconds": stats.audio_seconds + sum(p for _, p in units),
            "units": float(len(units)),
            "capped_units": float(stats.capped),
            "sentence_units": float(unit_policy == "sentences"),
        }

    def _render_unit(
        self, unit: str, speaker: str, instruct: str, stats: _UnitStats
    ) -> tuple[np.ndarray, int]:
        budget = token_budget(unit)
        unit_started = time.perf_counter()
        wavs, rate = self._qwen.generate_custom_voice(
            text=unit,
            language=LANGUAGE,
            speaker=speaker,
            instruct=instruct,
            do_sample=False,
            subtalker_dosample=False,
            max_new_tokens=budget,
        )
        samples = np.asarray(wavs[0], dtype=np.float32)
        stats.add(time.perf_counter() - unit_started, len(samples) / int(rate), budget)
        return samples, int(rate)

    def diagnostics(self) -> dict[str, float]:
        return {
            "allocated_mib": torch.cuda.memory_allocated() / MIB,
            "reserved_mib": torch.cuda.memory_reserved() / MIB,
            "bounded_units": float(DEFAULT_UNIT_POLICY == "bounded"),
            "sentence_units": float(DEFAULT_UNIT_POLICY == "sentences"),
            "sentence_target_chars": float(SENTENCE_TARGET_CHARS),
            **self._predictor,
        }


def _synthesis_units(text: str, policy: UnitPolicy) -> list[tuple[str, float]]:
    if policy == "sentences":
        return sentence_units(text)
    chunks = split_text(text.strip(), CHUNK_CHARS)
    return bounded_units(paused_units([split_synthesis_units(chunk) for chunk in chunks]))


def token_budget(unit: str) -> int:
    """Qwen's `max_new_tokens` for one synthesis unit, as the reference renderer sets it."""
    return min(MAX_NEW_TOKENS, max(MIN_NEW_TOKENS, len(unit) * 2))


class _UnitStats:
    """Render timings across a request's units, for the diagnostics line."""

    def __init__(self) -> None:
        self.render_seconds = self.slowest = self.audio_seconds = 0.0
        self.capped = 0
        self.last: dict[str, float] = {}

    def add(self, seconds: float, audio_seconds: float, budget: int) -> None:
        self.render_seconds += seconds
        self.slowest = max(self.slowest, seconds)
        self.audio_seconds += audio_seconds
        # A unit whose audio nearly fills its token budget ran away (docs/tech-debt.md);
        # normal speech uses ~40% of it.
        capped = audio_seconds * CODEC_HZ >= RUNAWAY_SHARE * budget
        self.capped += capped
        self.last = {"render_seconds": seconds, "capped": float(capped)}


def _encode(samples: np.ndarray, rate: int, output_path: Path) -> float:
    """Write `samples` as Ogg/Opus with the reference encoder; returns the seconds taken."""
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix=".resident-tts-", dir=output_path.parent) as temp:
        wav_path = Path(temp) / "narration.wav"
        sf.write(wav_path, samples, rate)
        wav_to_opus(wav_path, output_path)
    return time.perf_counter() - started
