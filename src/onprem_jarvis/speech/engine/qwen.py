"""Text-to-speech through the reference `render_longform_opus.py`.

Why the long-form renderer and not `tts_to_opus.py`: only the renderer applies
`split_synthesis_units()` (220-char units, comma fallback), the per-unit token
ceiling `min(1024, max(192, len(unit) * 2))` and the 0.12 s pauses. Those were
found empirically against Qwen's runaway-repetition failure, and running the
reference code is the only truly verbatim way to reuse them. It imports
`MODEL`, `gpu_lock` and `wav_to_opus` from `tts_to_opus.py`, so the model, the
lock file and the mono 48 kHz Ogg/Opus encoder are the same ones. It also loads
Qwen FP32 with `do_sample=False` and `subtalker_dosample=False`.

Never pass `--max-new-tokens`, `--max-chars` or `--pause-seconds`: the
defaults are the proven constants. See `docs/design/design-speech-synthesis-units.md`.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Final

from onprem_jarvis.core.observability import get_logger, log_fields, traced
from onprem_jarvis.speech.engine.staging import SPEAKING_INSTRUCTION, staged_text
from onprem_jarvis.speech.exceptions import EngineFailedError
from onprem_jarvis.speech.runner import ScriptRunner, parse_diagnostics

logger = get_logger(__name__)

RENDER_SCRIPT: Final = "render_longform_opus.py"
#: Imported by the renderer for the model, the GPU lock and the Opus encoder.
TTS_SCRIPT: Final = "tts_to_opus.py"


class QwenEngine:
    """Synthesizes speech by running the reference Qwen renderer.

    Args:
        runner: Runs the reference script.
        work_dir: Where per-request text and audio files are written and removed.
        timeout_s: Kill budget for one script run.
    """

    def __init__(self, runner: ScriptRunner, work_dir: Path, timeout_s: float) -> None:
        self._runner = runner
        self._work_dir = work_dir
        self._timeout_s = timeout_s

    @traced
    def synthesize(
        self, text: str, voice: str, cancel: threading.Event | None = None
    ) -> Iterator[bytes]:
        """Render `text` as mono 48 kHz Ogg/Opus.

        Args:
            text: Speakable text, already shaped by `text_prep`.
            voice: A Qwen built-in speaker, e.g. `Aiden`.
            cancel: Ignored: a script run cannot be stopped part-way here.

        Returns:
            The Ogg/Opus file, fully rendered before this returns.

        Raises:
            InvalidSpeechInputError: If `text` is blank.
            EngineFailedError: If the script fails or writes no audio.
            EngineTimeoutError: If the script runs past its budget.
        """
        del cancel  # a script run cannot be stopped part-way
        with staged_text(self._work_dir, text) as (text_path, audio_path):
            result = self._runner.run(
                RENDER_SCRIPT, self._args(text_path, audio_path, voice), self._timeout_s
            )
            audio = _read_output(audio_path)
        logger.info(
            "speech.synthesis.completed",
            extra=log_fields(
                text_chars=len(text),
                voice=voice,
                audio_bytes=len(audio),
                **parse_diagnostics(result.stdout),
            ),
        )
        return iter((audio,))

    @staticmethod
    def _args(text_path: Path, audio_path: Path, voice: str) -> list[str]:
        """Renderer arguments. Unit-splitting flags are left at their defaults."""
        return [
            str(text_path),
            "--output",
            str(audio_path),
            "--speaker",
            voice,
            "--instruct",
            SPEAKING_INSTRUCTION,
        ]


def _read_output(audio_path: Path) -> bytes:
    """Read the rendered file, failing loudly when the script wrote nothing."""
    if not audio_path.is_file():
        raise EngineFailedError(
            f"{RENDER_SCRIPT} exited cleanly but wrote no file at {audio_path.name}. "
            "Run it by hand on the GPU host to see its output."
        )
    audio = audio_path.read_bytes()
    if not audio:
        raise EngineFailedError(f"{RENDER_SCRIPT} wrote an empty audio file. Run it by hand.")
    return audio
