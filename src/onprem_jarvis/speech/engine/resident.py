"""Speech through one long-lived worker that keeps Whisper and Qwen on the GPU.

The worker (`onprem_jarvis.speech_worker`) runs under the voice-models interpreter
and holds `.gpu.lock` for its whole life, so requests are serialized here and
never take `GpuLock`. This module turns operations into worker requests, with
their files; `WorkerSupervisor` starts, queues for, restarts and cancels the
worker. See `docs/design/design-speech-resident-worker.md`.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Final

from onprem_jarvis.core.observability import get_logger, log_fields, traced
from onprem_jarvis.speech.engine.base import Segment
from onprem_jarvis.speech.engine.staging import SPEAKING_INSTRUCTION, staged_audio, staged_text
from onprem_jarvis.speech.engine.supervisor import WorkerSupervisor
from onprem_jarvis.speech.exceptions import EngineFailedError
from onprem_jarvis.speech_worker.protocol import SEGMENTS_ON, Op, Reply, segment_path

logger = get_logger(__name__)

_LANGUAGE: Final = "en"


class ResidentEngine:
    """Transcribes and synthesizes through the resident worker.

    Args:
        worker: Runs requests on the worker process, with its budgets.
        work_dir: Where per-request audio and text files are written and removed.
    """

    def __init__(self, worker: WorkerSupervisor, work_dir: Path) -> None:
        self._worker = worker
        self._work_dir = work_dir

    @traced
    def start(self) -> None:
        """Start the worker now rather than on the first request.

        Raises:
            EngineFailedError: The worker exited or did not load in time.
        """
        self._worker.start()

    def ready(self) -> bool:
        """True while a worker is loaded and alive. Never blocks."""
        return self._worker.ready()

    @traced
    def transcribe(self, audio: bytes, mime: str) -> str:
        """Transcribe `audio`; see `Transcriber`.

        Raises:
            InvalidSpeechInputError: `audio` is empty.
            EngineFailedError: The worker failed or died.
            EngineTimeoutError: No answer within the budget; the worker is replaced.
        """
        with staged_audio(self._work_dir, audio, mime) as audio_path:
            params = {"audio_path": str(audio_path), "language": _LANGUAGE}
            reply = self._worker.call(Op.TRANSCRIBE, params, cancel=None)
        transcript = (reply.text or "").strip()
        logger.info(
            "speech.transcription.completed",
            extra=log_fields(
                audio_bytes=len(audio),
                mime=mime,
                transcript_chars=len(transcript),
                **reply.diagnostics,
            ),
        )
        return transcript

    @traced
    def synthesize(
        self, text: str, voice: str, cancel: threading.Event | None = None
    ) -> Iterator[bytes]:
        """Render `text` as Ogg/Opus; see `Synthesizer`.

        Raises:
            InvalidSpeechInputError: `text` is blank.
            SpeechCancelledError: `cancel` was set first.
            EngineFailedError: The worker failed, died or wrote nothing.
            EngineTimeoutError: No answer within the budget; the worker is replaced.
        """
        with staged_text(self._work_dir, text) as (text_path, audio_path):
            params = _synthesis_params(text_path, audio_path, voice)
            reply = self._worker.call(Op.SYNTHESIZE, params, cancel)
            audio = audio_path.read_bytes() if audio_path.is_file() else b""
        if not audio:
            raise EngineFailedError("The speech worker reported success but wrote no audio.")
        logger.info(
            "speech.synthesis.completed",
            extra=log_fields(
                text_chars=len(text), voice=voice, audio_bytes=len(audio), **reply.diagnostics
            ),
        )
        return iter((audio,))

    @traced
    def synthesize_segments(
        self,
        text: str,
        voice: str,
        on_segment: Callable[[Segment], None],
        cancel: threading.Event | None = None,
    ) -> None:
        """Render `text` one unit at a time, passing each unit's file and text to `on_segment`.

        Each file is delivered as soon as the worker writes it, while later
        units still render. If `on_segment` raises, the rest is cancelled and
        its exception propagates once the worker has stopped.

        Raises:
            InvalidSpeechInputError: `text` is blank.
            SpeechCancelledError: `cancel` was set first.
            EngineFailedError: The worker failed, died or announced a missing file.
            EngineTimeoutError: No answer within the budget; the worker is replaced.
        """
        delivered = 0
        with staged_text(self._work_dir, text) as (text_path, audio_path):

            def deliver(event: Reply) -> None:
                nonlocal delivered
                index = event.segment if event.segment is not None else -1
                path = segment_path(audio_path, index)
                audio = path.read_bytes() if path.is_file() else b""
                if not audio:
                    raise EngineFailedError(
                        f"The speech worker announced segment {index} but wrote no audio."
                    )
                path.unlink()
                logger.info(
                    "speech.segment.sent",
                    extra=log_fields(segment=index, audio_bytes=len(audio), **event.diagnostics),
                )
                on_segment(Segment(audio, event.text or ""))
                delivered += 1

            params = {**_synthesis_params(text_path, audio_path, voice), "segments": SEGMENTS_ON}
            reply = self._worker.call(Op.SYNTHESIZE, params, cancel, deliver)
        logger.info(
            "speech.synthesis.completed",
            extra=log_fields(
                text_chars=len(text), voice=voice, segments=delivered, **reply.diagnostics
            ),
        )


def _synthesis_params(text_path: Path, audio_path: Path, voice: str) -> dict[str, str]:
    return {
        "text_path": str(text_path),
        "output_path": str(audio_path),
        "speaker": voice,
        "instruct": SPEAKING_INSTRUCTION,
    }
