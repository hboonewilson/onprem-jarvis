"""No speech at all: the bridge that only reads and writes (`SPEECH_CLIENT=none`).

For a machine with no speech service to point at, and for trying the agent,
the page and the protocol without one. A text turn runs to completion and
sends no audio; a voice turn fails on the recording, because nothing here can
hear it.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Final

from onprem_jarvis.bridge.exceptions import TranscriptionError
from onprem_jarvis.bridge.speech import SpeechCapabilities
from onprem_jarvis.bridge.turn_ports import SpeechSegment
from onprem_jarvis.core.observability import get_logger, log_fields

logger = get_logger(__name__)

#: Never has a member: `none` speaks nothing, and an empty iteration keeps
#: `synthesize_segments` an async generator like every other client's.
_NO_SEGMENTS: Final[tuple[SpeechSegment, ...]] = ()


class NoSpeech:
    """A `SpeechBackend` that neither hears nor speaks."""

    capabilities: Final = SpeechCapabilities(transcription=False, synthesis=False)

    async def transcribe(self, audio: bytes, mime: str) -> str:
        """Always fails: there is nothing to transcribe with.

        Raises:
            TranscriptionError: Always, naming the setting to change.
        """
        raise TranscriptionError(
            f"SPEECH_CLIENT=none: this bridge has no speech service, so {len(audio)} bytes of "
            f"{mime} cannot be transcribed. Type the turn instead, or set SPEECH_CLIENT to "
            "jarvis or openai."
        )

    async def synthesize_segments(self, text: str) -> AsyncIterator[SpeechSegment]:
        """Speak nothing, so the turn completes with its text reply alone."""
        logger.info("bridge.speech.none.silent", extra=log_fields(chars=len(text)))
        for segment in _NO_SEGMENTS:  # pragma: no cover - `none` never has a segment
            yield segment
