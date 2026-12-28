"""Shared harness for the turn-controller tests.

`TurnController` drives a turn through three collaborators, so every test
needs the same fakes wired together and an event loop to run them on.
`test_turn.py` and `test_turn_control.py` both build on this.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import cast

from onprem_jarvis.bridge.agent import (
    AgentEvent,
    ReplyDelta,
    ReplyFinal,
)
from onprem_jarvis.bridge.brief import Briefing
from onprem_jarvis.bridge.redaction import Redactor
from onprem_jarvis.bridge.skills import SkillCatalog
from onprem_jarvis.bridge.turn import TurnController
from onprem_jarvis.bridge.turn_ports import TurnSpeech
from onprem_jarvis.bridge.turn_steps import TurnSteps
from onprem_jarvis.bridge.voice_sessions import VoiceSessions
from onprem_jarvis.protocol import (
    AudioHeader,
    Error,
    TurnBegin,
    TurnBeginPayload,
    TurnMode,
)

from .fake_turn_deps import FakeAgent, FakeSpeech, RecordingChannel

SESSION = "agent:main:voice"
REPLY: list[AgentEvent] = [ReplyDelta("It is "), ReplyDelta("noon."), ReplyFinal("It is noon.")]


class Rig:
    def __init__(
        self,
        agent: FakeAgent | None = None,
        speech: TurnSpeech | None = None,
        *,
        brief_prompt: str = "",
        skills: SkillCatalog | None = None,
    ) -> None:
        self.agent = agent or FakeAgent(REPLY)
        # Most tests script the fake; one that injects another speech client
        # (`test_speech_none`) drives it through the port and reads nothing here.
        self.speech = cast("FakeSpeech", speech or FakeSpeech())
        self.channel = RecordingChannel()
        self.sessions = VoiceSessions(SESSION, None)
        steps = TurnSteps(
            self.agent,
            self.speech,
            self.channel,
            Redactor(),
            sessions=self.sessions,
            briefing=Briefing(brief_prompt, skills),
        )
        self.turns = TurnController(
            steps, self.channel, sessions=self.sessions, max_recording_bytes=64
        )

    def errors(self) -> list[Error]:
        return [m for m in self.channel.messages if isinstance(m, Error)]


def run(scenario: Callable[[Rig], Awaitable[None]], rig: Rig | None = None) -> Rig:
    rig = rig or Rig()

    async def main() -> None:
        await scenario(rig)
        await rig.turns.wait()

    asyncio.run(main())
    return rig


def text_turn(turn: str | None = "t-1", text: str | None = "what time is it") -> TurnBegin:
    return TurnBegin(turn=turn, payload=TurnBeginPayload(mode=TurnMode.TEXT, text=text))


def voice_turn(turn: str = "t-1") -> TurnBegin:
    return TurnBegin(turn=turn, payload=TurnBeginPayload(mode=TurnMode.VOICE))


def chunk(seq: int, *, final: bool = False, turn: str = "t-1") -> AudioHeader:
    return AudioHeader(turn=turn, seq=seq, final=final, mime="audio/mp4")
