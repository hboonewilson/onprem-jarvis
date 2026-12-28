"""Fakes for the turn state machine's collaborators."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from typing import Any

from onprem_jarvis.bridge.agent import AgentEvent, AgentRequest
from onprem_jarvis.bridge.agent_openclaw import openclaw_message
from onprem_jarvis.bridge.exceptions import NothingToSpeakError, SynthesisError, TranscriptionError
from onprem_jarvis.bridge.turn_ports import SpeechSegment
from onprem_jarvis.protocol import Message, SkillInfo, TurnContextPayload, TurnPhase


class FakeAgent:
    """Streams scripted events; optionally blocks before the last one."""

    def __init__(self, events: Sequence[AgentEvent] = (), *, block: bool = False) -> None:
        self.events = list(events)
        self.block = block
        self.sent: list[tuple[str, str]] = []
        self.aborted: list[str] = []
        self.error: BaseException | None = None
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def send(self, session_key: str, request: AgentRequest) -> AsyncIterator[AgentEvent]:
        # Recorded as OpenClaw would receive it, so tests read the whole message.
        self.sent.append((session_key, openclaw_message(request)))
        self.started.set()
        if self.error is not None:
            raise self.error
        for index, event in enumerate(self.events):
            if self.block and index == len(self.events) - 1:
                await self.release.wait()
            yield event

    async def abort(self, session_key: str) -> None:
        self.aborted.append(session_key)


class FakeSpeech:
    """Returns a fixed transcript and fixed audio segments, or raises on demand."""

    def __init__(
        self,
        *,
        transcript: str = "what time is it",
        segments: Sequence[bytes] = (b"OggS",),
    ) -> None:
        self.transcript = transcript
        self.segments = list(segments)
        self.fail_stt = False
        self.fail_tts = False
        #: Raise SynthesisError after this many segments.
        self.fail_tts_after: int | None = None
        self.nothing_to_say = False
        self.transcribed: list[tuple[bytes, str]] = []
        self.synthesized: list[str] = []

    async def transcribe(self, audio: bytes, mime: str) -> str:
        self.transcribed.append((audio, mime))
        if self.fail_stt:
            raise TranscriptionError("stub STT failure")
        return self.transcript

    async def synthesize_segments(self, text: str) -> AsyncIterator[SpeechSegment]:
        self.synthesized.append(text)
        if self.fail_tts:
            raise SynthesisError("stub TTS failure")
        if self.nothing_to_say:
            raise NothingToSpeakError("only code")
        for index, segment in enumerate(self.segments):
            if index == self.fail_tts_after:
                raise SynthesisError("stub TTS failure part-way")
            yield SpeechSegment(text=f"Part {index}.", audio=segment)


class RecordingChannel:
    """Records what would have been sent to the browser."""

    def __init__(self) -> None:
        self.messages: list[Message] = []
        self.audio: list[tuple[str, bytes]] = []
        #: Everything sent, in order: message types and "audio".
        self.sent: list[str] = []
        self.ended: list[str] = []
        self.fail_with: BaseException | None = None
        #: `turn_began` calls: (turn, phase, heard, context skills).
        self.began: list[tuple[str, TurnPhase, str | None, list[str]]] = []
        self.sessions_ended = 0
        #: The agent session each `turn_began` named.
        self.began_in: list[str] = []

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
        self.began.append((turn, phase, heard, list(context.skills)))
        self.began_in.append(session)
        self.sent.append("began")

    async def session_ended(self) -> None:
        self.sessions_ended += 1

    async def send(self, message: Message) -> None:
        if self.fail_with is not None:
            raise self.fail_with
        self.messages.append(message)
        self.sent.append(str(message.type))

    def reply_audio(self, turn: str) -> RecordingReplyAudio:
        return RecordingReplyAudio(self, turn)

    def types(self) -> list[str]:
        """Message types sent, with status messages shown as `status:<phase>`."""
        return [
            f"status:{m.payload.phase}" if m.type == "status" else str(m.type)  # type: ignore[union-attr]
            for m in self.messages
        ]


class RecordingReplyAudio:
    """Records one turn's segments into its channel."""

    def __init__(self, channel: RecordingChannel, turn: str) -> None:
        self._channel = channel
        self._turn = turn
        self.segments = 0

    async def send_segment(self, audio: bytes) -> int:
        self._channel.audio.append((self._turn, audio))
        self._channel.sent.append("audio")
        self.segments += 1
        return 1

    async def end(self) -> None:
        self._channel.ended.append(self._turn)


class RecordingSink:
    """Records raw frames, standing in for a browser WebSocket."""

    def __init__(self) -> None:
        self.frames: list[str | bytes] = []

    async def send(self, frame: str | bytes) -> None:
        self.frames.append(frame)


def skill(name: str, **overrides: Any) -> dict[str, Any]:
    """One `skills.status` entry, usable unless overridden."""
    entry: dict[str, Any] = {
        "name": name,
        "description": f"About {name}.",
        "eligible": True,
        "disabled": False,
        "userInvocable": True,
        "filePath": f"/secret/{name}/SKILL.md",
    }
    return {**entry, **overrides}


class FakeSkillSource:
    """Lists the named skills, or raises on demand."""

    def __init__(self, *names: str) -> None:
        self.skills = [SkillInfo(name=name, description=f"About {name}.") for name in names]
        self.calls = 0
        self.error: BaseException | None = None

    async def list_skills(self) -> list[SkillInfo]:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return list(self.skills)
