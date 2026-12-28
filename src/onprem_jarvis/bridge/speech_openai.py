"""Any OpenAI-compatible speech server as this bridge's speech client.

Speaches, and anything else serving `POST /v1/audio/speech` and
`POST /v1/audio/transcriptions`, can replace this project's own speech
service (docs/plans/completed/plan-open-source.md, slice 3).

Two differences from `speech_client` shape this module:

- **The request is OpenAI's**: `model`, `input`, `voice` and
  `response_format: "opus"`, not this project's `text` and `voice`.
- **There is no `/segments` route**, so the bridge does the work that route
  does: it shapes the reply for speech, splits it into sentences
  (`onprem_jarvis.core.text_prep`) and asks for one sentence at a time. Each is
  yielded as it is rendered, so the page starts playing on the first instead
  of waiting for the whole reply.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Final

import httpx

from onprem_jarvis.bridge.config_speech import OpenAISpeechSettings
from onprem_jarvis.bridge.exceptions import (
    NothingToSpeakError,
    SynthesisError,
    TranscriptionError,
)
from onprem_jarvis.bridge.speech import SpeechCapabilities, TranscriptionBody, post_or_fail
from onprem_jarvis.bridge.speech_http import SpeechHttp
from onprem_jarvis.bridge.turn_ports import SpeechSegment
from onprem_jarvis.core.observability import get_logger, log_fields, traced
from onprem_jarvis.core.text_prep import prepare_for_speech, split_sentences

logger = get_logger(__name__)

#: Ogg/Opus, the one container the page's player takes.
RESPONSE_FORMAT: Final = "opus"
#: The setting an operator fixes when the server cannot be reached.
_SETTING: Final = "SPEECH_OPENAI_BASE_URL"
_SPEECH_PATH: Final = "/audio/speech"
_TRANSCRIPTIONS_PATH: Final = "/audio/transcriptions"
_AUDIO_FILENAME: Final = "audio"
#: One recording. A CPU Whisper is slow, and the caller has nothing to show
#: until it answers.
STT_TIMEOUT_S: Final = 120.0
#: One sentence, not a whole reply: a CPU voice model is slower than real time.
SENTENCE_TIMEOUT_S: Final = 120.0


class OpenAISpeechClient:
    """An OpenAI-compatible speech server as a `SpeechBackend`.

    Args:
        transport: POSTs to the server with this bridge's identity and, when
            the settings carry a key, its bearer token.
        settings: Where the server is, and which models it should use.
        voice: Voice name sent with every synthesis request.
    """

    capabilities: Final = SpeechCapabilities(transcription=True, synthesis=True)

    def __init__(
        self, transport: SpeechHttp, settings: OpenAISpeechSettings, *, voice: str
    ) -> None:
        self._transport = transport
        self._settings = settings
        self._voice = voice
        self._speech_url = settings.base_url + _SPEECH_PATH
        self._transcriptions_url = settings.base_url + _TRANSCRIPTIONS_PATH

    @traced
    async def transcribe(self, audio: bytes, mime: str) -> str:
        """Turn recorded audio into text with the configured transcription model.

        Args:
            audio: The complete recording, in whatever container the browser made.
            mime: The MIME type the browser reported, passed through untouched.

        Returns:
            The transcript.

        Raises:
            TranscriptionError: Empty audio, unreachable server, error status
                or a body with no string `text`.
        """
        if not audio:
            raise TranscriptionError("Refusing to transcribe empty audio; the browser sent none.")
        response = await post_or_fail(
            self._transport,
            "transcribe",
            self._transcriptions_url,
            failure=TranscriptionError,
            setting=_SETTING,
            files={"file": (_AUDIO_FILENAME, audio, mime)},
            data={"model": self._settings.stt_model},
            timeout=STT_TIMEOUT_S,
        )
        if response.is_error:
            raise TranscriptionError(
                f"Speech server returned HTTP {response.status_code} for transcription of "
                f"{len(audio)} bytes of {mime} with SPEECH_OPENAI_STT_MODEL="
                f"{self._settings.stt_model}. Check the model name and the server's logs."
            )
        text = _transcript(response)
        logger.info(
            "bridge.speech.transcribed",
            extra=log_fields(audio_bytes=len(audio), mime=mime, chars=len(text)),
        )
        return text

    @traced
    async def synthesize_segments(self, text: str) -> AsyncIterator[SpeechSegment]:
        """Speak `text` a sentence at a time, yielding each as it is rendered.

        Raises:
            NothingToSpeakError: The reply had nothing speakable; before any request.
            SynthesisError: The server was unreachable, returned an error, or
                returned no audio; before any segment or part-way.
        """
        sentences = split_sentences(prepare_for_speech(text, self._settings.max_spoken_chars))
        if not sentences:
            raise NothingToSpeakError(f"Nothing speakable in {len(text)} chars of reply.")
        audio_bytes = 0
        for sentence in sentences:
            audio = await self._speak(sentence)
            audio_bytes += len(audio)
            yield SpeechSegment(text=sentence, audio=audio)
        logger.info(
            "bridge.speech.synthesized",
            extra=log_fields(chars=len(text), segments=len(sentences), audio_bytes=audio_bytes),
        )

    async def _speak(self, sentence: str) -> bytes:
        """One sentence as a complete Ogg/Opus file.

        Raises:
            SynthesisError: The server was unreachable, failed, or sent no audio.
        """
        response = await post_or_fail(
            self._transport,
            "synthesize",
            self._speech_url,
            failure=SynthesisError,
            setting=_SETTING,
            json={
                "model": self._settings.tts_model,
                "input": sentence,
                "voice": self._voice,
                "response_format": RESPONSE_FORMAT,
            },
            timeout=SENTENCE_TIMEOUT_S,
        )
        if response.is_error:
            raise SynthesisError(
                f"Speech server returned HTTP {response.status_code} for synthesis of "
                f"{len(sentence)} chars with SPEECH_OPENAI_TTS_MODEL="
                f"{self._settings.tts_model} and voice {self._voice}. Check the model and "
                "voice names against the server's /v1/models, and its logs."
            )
        if not response.content:
            raise SynthesisError(
                f"Speech server returned no audio for {len(sentence)} chars. Check that "
                f"{_SETTING} points at the API root and that it supports "
                f"response_format={RESPONSE_FORMAT}."
            )
        _warn_unless_audio(response)
        return response.content


def _transcript(response: httpx.Response) -> str:
    """The transcript in a transcription body.

    Raises:
        TranscriptionError: The body had no string `text` field.
    """
    try:
        return TranscriptionBody.model_validate_json(response.content).text
    except ValueError as error:
        raise TranscriptionError(
            "Speech server's transcription body had no string 'text' field. Check that "
            f"{_SETTING} points at an OpenAI-compatible API root."
        ) from error


def _warn_unless_audio(response: httpx.Response) -> None:
    """Note a content type that is not audio, without refusing the bytes.

    Servers that do send Ogg/Opus label it inconsistently, so the content type
    is reported rather than enforced; the page finds out either way.
    """
    content_type = response.headers.get("content-type", "")
    if not content_type.startswith("audio/"):
        logger.warning(
            "bridge.speech.openai.content_type.unexpected",
            extra=log_fields(content_type=content_type, audio_bytes=len(response.content)),
        )
