"""Speech-to-text through the reference `transcribe_opus.py`.

Whisper large-v3-turbo, FP16, PyAV decoding to mono 16 kHz. All of that lives
in the script; this class only moves bytes to a file and text back.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from onprem_jarvis.core.observability import get_logger, log_fields, traced
from onprem_jarvis.speech.engine.staging import staged_audio
from onprem_jarvis.speech.runner import ScriptRunner, parse_diagnostics

logger = get_logger(__name__)

TRANSCRIBE_SCRIPT: Final = "transcribe_opus.py"


class WhisperEngine:
    """Transcribes audio by running the reference Whisper script.

    Args:
        runner: Runs the reference script.
        work_dir: Where the per-request audio file is written and removed.
        timeout_s: Kill budget for one script run.
    """

    def __init__(self, runner: ScriptRunner, work_dir: Path, timeout_s: float) -> None:
        self._runner = runner
        self._work_dir = work_dir
        self._timeout_s = timeout_s

    @traced
    def transcribe(self, audio: bytes, mime: str) -> str:
        """Transcribe `audio`.

        Args:
            audio: Encoded audio exactly as the client recorded it.
            mime: The MIME type the client reported, e.g. `audio/mp4` on iOS.

        Returns:
            The transcript, stripped. Empty when nothing was said.

        Raises:
            InvalidSpeechInputError: If `audio` is empty.
            EngineFailedError: If the script fails.
            EngineTimeoutError: If the script runs past its budget.
        """
        with staged_audio(self._work_dir, audio, mime) as audio_path:
            result = self._runner.run(
                TRANSCRIBE_SCRIPT, [str(audio_path), "--plain"], self._timeout_s
            )
        transcript = result.stdout.strip()
        # stderr only: in --plain mode stdout is the transcript itself.
        diagnostics = parse_diagnostics(result.stderr)
        logger.info(
            "speech.transcription.completed",
            extra=log_fields(
                audio_bytes=len(audio),
                mime=mime,
                transcript_chars=len(transcript),
                **diagnostics,
            ),
        )
        return transcript
