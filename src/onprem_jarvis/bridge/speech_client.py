"""HTTP client for this project's own speech service (`SPEECH_CLIENT=jarvis`).

One adapter behind the seam in `speech`; `speech_openai` and `speech_none` are
the others (`docs/design/design-speech-client-modes.md`).

The bridge never imports `onprem_jarvis.speech`; it talks to it over HTTP exactly as
it will once the service moves into a container. Endpoints are full URLs
(`STT_URL`, `TTS_URL`) so any compatible backend can stand in.

Requests go through an injected `SpeechHttp`, which carries this machine's
identity and the trace context.

Replies are fetched sentence by sentence from `{TTS_URL}/segments`
(`docs/design/design-speech-http-api.md`); a backend without that route answers 404
and the whole reply is fetched from `TTS_URL` as one segment.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Final

import httpx
from pydantic import ValidationError

from onprem_jarvis.bridge.exceptions import (
    NothingToSpeakError,
    SynthesisError,
    TranscriptionError,
)
from onprem_jarvis.bridge.speech import SpeechCapabilities, TranscriptionBody, post_or_fail
from onprem_jarvis.bridge.speech_http import SpeechHttp
from onprem_jarvis.bridge.speech_records import read_records
from onprem_jarvis.bridge.turn_ports import SpeechSegment
from onprem_jarvis.core.observability import get_logger, log_fields, traced

logger = get_logger(__name__)

# Longer than the speech service's own worst case (queue wait + operation
# timeout: 30 + 30 s and 30 + 90 s by default), so its error arrives before we
# give up. Checked by tests/unit/test_speech_timeouts_contract.py.
STT_TIMEOUT_S: Final = 75.0
TTS_TIMEOUT_S: Final = 135.0
_AUDIO_FILENAME: Final = "audio"
#: The speech service's input bound (`onprem_jarvis.speech.api.MAX_INPUT_CHARS`, not
#: importable here). It speaks only the opening sentences, so the cut never
#: changes what is said.
MAX_SPEECH_INPUT_CHARS: Final = 64 * 1024
_NOTHING_TO_SPEAK: Final = "no_speakable_text"
_SEGMENTS_PATH: Final = "/segments"
_NOT_FOUND: Final = 404


class SpeechClient:
    """Calls the speech service's transcription and synthesis routes.

    Args:
        transport: POSTs to the service with this bridge's identity.
        stt_url: Full transcription endpoint URL.
        tts_url: Full synthesis endpoint URL.
        voice: Voice name sent with every synthesis request.
    """

    capabilities: Final = SpeechCapabilities(transcription=True, synthesis=True)

    def __init__(self, transport: SpeechHttp, *, stt_url: str, tts_url: str, voice: str) -> None:
        self._transport = transport
        self._stt_url = stt_url
        self._tts_url = tts_url
        self._segments_url = tts_url.rstrip("/") + _SEGMENTS_PATH
        self._voice = voice

    @traced
    async def transcribe(self, audio: bytes, mime: str) -> str:
        """Turn recorded audio into text.

        Args:
            audio: The complete recording, in whatever container the browser made.
            mime: The MIME type the browser reported, passed through untouched.
        Returns:
            The transcript.
        Raises:
            TranscriptionError: Empty audio, unreachable service, error status or invalid text.
        """
        if not audio:
            raise TranscriptionError("Refusing to transcribe empty audio; the browser sent none.")
        response = await post_or_fail(
            self._transport,
            "transcribe",
            self._stt_url,
            failure=TranscriptionError,
            setting="STT_URL",
            files={"file": (_AUDIO_FILENAME, audio, mime)},
            timeout=STT_TIMEOUT_S,
        )
        if response.is_error:
            raise TranscriptionError(
                f"Speech service returned HTTP {response.status_code} for transcription of "
                f"{len(audio)} bytes of {mime}. See the speech service logs."
            )
        try:
            text = TranscriptionBody.model_validate_json(response.content).text
        except ValidationError as error:
            raise TranscriptionError(
                "Speech service transcription body had no string 'text' field."
            ) from error
        logger.info(
            "bridge.speech.transcribed",
            extra=log_fields(audio_bytes=len(audio), mime=mime, chars=len(text)),
        )
        return text

    @traced
    async def synthesize(self, text: str) -> bytes:
        """Render reply text as audio.

        Args:
            text: Reply text; the speech service shapes it for speech.

        Returns:
            The complete audio file, Ogg/Opus from the reference service.

        Raises:
            SynthesisError: The service was unreachable, returned an error
                status, or returned something that is not audio.
        """
        response = await post_or_fail(
            self._transport,
            "synthesize",
            self._tts_url,
            failure=SynthesisError,
            setting="TTS_URL",
            json=self._synthesis_body(text),
            timeout=TTS_TIMEOUT_S,
        )
        _raise_for_synthesis_error(response, text)
        content_type = response.headers.get("content-type", "")
        if not response.content or not content_type.startswith("audio/"):
            raise SynthesisError(
                f"Speech service returned {len(response.content)} bytes of '{content_type}', "
                f"not audio. Check TTS_URL points at the synthesis route."
            )
        logger.info(
            "bridge.speech.synthesized",
            extra=log_fields(chars=len(text), audio_bytes=len(response.content)),
        )
        return response.content

    @traced
    async def synthesize_segments(self, text: str) -> AsyncIterator[SpeechSegment]:
        """Yield each synthesis unit's text and complete Ogg/Opus file as it finishes.

        Raises:
            NothingToSpeakError: The reply had nothing speakable; before any segment.
            SynthesisError: The service was unreachable, returned an error, or
                its stream stopped part-way (after the segments already yielded).
        """
        segments = audio_bytes = 0
        try:
            async with self._transport.request(
                "synthesize_segments",
                self._segments_url,
                json=self._synthesis_body(text),
                timeout=TTS_TIMEOUT_S,
            ) as response:
                if response.status_code == _NOT_FOUND:
                    whole = None
                else:
                    if response.is_error:
                        await response.aread()  # the error body names its code
                    _raise_for_synthesis_error(response, text)
                    async for segment in read_records(response.aiter_bytes(), text):
                        segments, audio_bytes = segments + 1, audio_bytes + len(segment.audio)
                        yield segment
                    whole = b""
        except httpx.HTTPError as error:
            raise SynthesisError(
                f"Speech service unreachable at {self._segments_url} ({type(error).__name__}) "
                f"after {segments} segment(s). Check that it is running and TTS_URL is right."
            ) from error
        if whole is None:  # not a Jarvis speech service: one file, one segment
            whole = await self.synthesize(text)
            segments, audio_bytes = 1, len(whole)
            yield SpeechSegment(text=text, audio=whole)
        logger.info(
            "bridge.speech.synthesized",
            extra=log_fields(chars=len(text), segments=segments, audio_bytes=audio_bytes),
        )

    def _synthesis_body(self, text: str) -> dict[str, str]:
        return {"text": text[:MAX_SPEECH_INPUT_CHARS], "voice": self._voice}


def _raise_for_synthesis_error(response: httpx.Response, text: str) -> None:
    """Map a failed synthesis response to the bridge's errors; a success passes."""
    if _error_code(response) == _NOTHING_TO_SPEAK:
        raise NothingToSpeakError(f"Nothing speakable in {len(text)} chars of reply.")
    if response.is_error:
        raise SynthesisError(
            f"Speech service returned HTTP {response.status_code} for synthesis of "
            f"{len(text)} chars. See the speech service logs."
        )


def _error_code(response: httpx.Response) -> str | None:
    """The service's `error.code`, if the response carries one."""
    if not response.is_error:
        return None
    try:
        code = response.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return None
    return code if isinstance(code, str) else None
