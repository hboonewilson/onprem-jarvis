"""The speech seam: what the bridge needs from whatever hears and speaks for it.

A client is chosen by `SPEECH_CLIENT` in `app`, through `speech_factory`.
This project's own speech service (`speech_client`) is one adapter, any
OpenAI-compatible speech server (`speech_openai`) another, and `speech_none`
needs nothing running at all (docs/plans/completed/plan-open-source.md, slice 3).

Each client declares its `SpeechCapabilities`, so a caller asks what this
bridge can do rather than which client it configured.

Shaped like the agent seam in `agent`: `SpeechBackend` is the whole interface,
and `turn_ports.TurnSpeech` is the slice one turn needs. `SpeechSegment` stays
in `turn_ports` with the other shapes a turn passes around.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, ConfigDict

from onprem_jarvis.bridge.exceptions import SpeechClientError
from onprem_jarvis.bridge.speech_http import SpeechHttp
from onprem_jarvis.bridge.turn_ports import SpeechSegment


@dataclass(frozen=True)
class SpeechCapabilities:
    """What a speech client can do.

    Attributes:
        transcription: It turns a recording into text, so voice turns work.
        synthesis: It speaks a reply, so a turn can be heard as well as read.
    """

    transcription: bool = False
    synthesis: bool = False


class SpeechBackend(Protocol):
    """A speech service the bridge can talk to, or the absence of one."""

    @property
    def capabilities(self) -> SpeechCapabilities:
        """What this client can do."""

    async def transcribe(self, audio: bytes, mime: str) -> str:
        """Turn a complete recording into text.

        Raises:
            TranscriptionError: Empty audio, an unreachable or failing
                service, or a body with no text. Without
                `capabilities.transcription`, always.
        """

    def synthesize_segments(self, text: str) -> AsyncIterator[SpeechSegment]:
        """Yield each spoken unit of `text` as its audio is ready.

        Yielding early is what lets the page start playing before the whole
        reply is rendered.

        Raises:
            NothingToSpeakError: Nothing speakable, before any segment.
            SynthesisError: The service failed, before any segment or part-way.
        """


class TranscriptionBody(BaseModel):
    """The `{"text": ...}` body every transcription route returns."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    text: str


async def post_or_fail(
    transport: SpeechHttp,
    operation: str,
    url: str,
    *,
    failure: type[SpeechClientError],
    setting: str,
    **kwargs: Any,
) -> httpx.Response:
    """POST and read the whole body, naming the URL and its setting if unreachable.

    Args:
        transport: Carries this bridge's identity and the trace context.
        operation: Short name for the logs and the span, e.g. `transcribe`.
        url: The full endpoint URL.
        failure: The error to raise when the service cannot be reached.
        setting: The variable an operator would fix, e.g. `TTS_URL`.
        **kwargs: Passed to the request (`json`, `files`, `data`, `timeout`).

    Returns:
        The response, read; its status is the caller's to judge.

    Raises:
        SpeechClientError: Of type `failure`, when the service is unreachable.
    """
    try:
        return await transport.post(operation, url, **kwargs)
    except httpx.HTTPError as error:
        raise failure(
            f"Speech service unreachable at {url} ({type(error).__name__}). "
            f"Check that it is running and {setting} is right."
        ) from error
