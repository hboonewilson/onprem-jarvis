"""What the turn state machine needs from its collaborators.

Small Protocols, so `turn` depends on abstractions and is tested with fakes;
any `AgentBackend`, `SpeechClient` and `TurnAudience` satisfy them.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol

from onprem_jarvis.bridge.agent import AgentEvent, AgentRequest
from onprem_jarvis.bridge.exceptions import NothingToSpeakError, SynthesisError, TranscriptionError
from onprem_jarvis.core.exceptions import JarvisError
from onprem_jarvis.protocol import ErrorCode, Message, TurnContextPayload, TurnPhase


@dataclass(frozen=True)
class SpeechSegment:
    """One spoken unit of a reply, about a sentence.

    Attributes:
        text: What it says, as the speech service shaped it; the caption.
        audio: A complete Ogg/Opus file.
    """

    text: str
    audio: bytes


class TurnAgent(Protocol):
    """The slice of `AgentBackend` a turn needs."""

    def send(self, session_key: str, request: AgentRequest) -> AsyncIterator[AgentEvent]:
        """Stream a run's events until a terminal one."""

    async def abort(self, session_key: str) -> None:
        """Abort the session's active run."""


class SessionKeys(Protocol):
    """The slice of `VoiceSessions` a turn needs: which conversation it is in."""

    @property
    def current(self) -> str:
        """The key turns are sent to now."""

    def rotate(self) -> str:
        """Move to a fresh conversation and return its key."""


class TurnSpeech(Protocol):
    """The slice of the speech seam (`speech.SpeechBackend`) a turn needs."""

    async def transcribe(self, audio: bytes, mime: str) -> str:
        """Audio to text."""

    def synthesize_segments(self, text: str) -> AsyncIterator[SpeechSegment]:
        """Text to audio, one segment at a time as each is rendered."""


class ReplyChannel(Protocol):
    """Where a reply's frames go: one browser, or every watching page."""

    async def send(self, message: Message) -> None:
        """Send one control message."""

    def reply_audio(self, turn: str) -> ReplyAudioSink:
        """A sender for `turn`'s spoken reply."""


class TurnChannel(ReplyChannel, Protocol):
    """The slice of `TurnAudience` a turn needs: every watching page, and the record."""

    async def turn_began(
        self,
        turn: str,
        *,
        session: str,
        phase: TurnPhase,
        label: str,
        context: TurnContextPayload,
        heard: str | None,
    ) -> None:
        """Start the latest turn's record, in the agent session `session`."""

    async def session_ended(self) -> None:
        """Forget the latest turn."""


class ReplyAudioSink(Protocol):
    """The slice of `ReplyAudio` a turn needs."""

    @property
    def segments(self) -> int:
        """Segments sent so far."""

    async def send_segment(self, audio: bytes) -> int:
        """Send one segment as `tts.chunk` frames; returns how many."""

    async def end(self) -> None:
        """Say that no more segments are coming."""


class TurnError(JarvisError):
    """Ends a turn with an `error` frame for the browser.

    Args:
        code: Machine-readable code, e.g. `ErrorCode.STT_FAILED`.
        message: Shown to the user; says what to do next.
        retryable: Whether the browser should offer a retry.
    """

    def __init__(self, code: ErrorCode, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


async def reply_segments(speech: TurnSpeech, text: str) -> AsyncIterator[SpeechSegment]:
    """A reply's audio segments; none when it has nothing speakable.

    Raises:
        TurnError: `tts_failed`. Not retryable: the reply text is complete.
    """
    try:
        async for segment in speech.synthesize_segments(text):
            yield segment
    except NothingToSpeakError:
        return
    except SynthesisError as error:
        raise TurnError(
            ErrorCode.TTS_FAILED,
            "Speech is unavailable; the reply text is complete.",
            retryable=False,
        ) from error


async def transcribe_recording(speech: TurnSpeech, audio: bytes, mime: str) -> str:
    """Transcribe a recording, insisting on some words.

    Raises:
        TurnError: `stt_failed` or `stt_empty`; both retryable.
    """
    try:
        text = (await speech.transcribe(audio, mime)).strip()
    except TranscriptionError as error:
        raise TurnError(
            ErrorCode.STT_FAILED, "Couldn't transcribe that. Try again.", retryable=True
        ) from error
    if not text:
        raise TurnError(ErrorCode.STT_EMPTY, "Didn't catch anything. Try again.", retryable=True)
    return text
