"""What a turn does once it has started: hear, ask the agent, speak the reply.

`turn.TurnController` owns the lifecycle (one turn at a time, abort, cancel);
this module owns the steps inside one turn, in order. **The text reply is sent
before synthesis starts**, so a speech failure still delivers the answer.
"""

from __future__ import annotations

from onprem_jarvis.bridge.brief import Briefing
from onprem_jarvis.bridge.exceptions import AgentError
from onprem_jarvis.bridge.redaction import Redactor
from onprem_jarvis.bridge.turn_ports import (
    SessionKeys,
    TurnAgent,
    TurnChannel,
    TurnError,
    TurnSpeech,
    transcribe_recording,
)
from onprem_jarvis.bridge.turn_progress import TurnProgress
from onprem_jarvis.bridge.turn_reply import relay_reply
from onprem_jarvis.bridge.turn_speech import speak_reply
from onprem_jarvis.bridge.turn_status import TOOLS_LABEL
from onprem_jarvis.core.exceptions import OperationTimeoutError
from onprem_jarvis.core.observability import get_logger, log_fields, traced
from onprem_jarvis.protocol import (
    ErrorCode,
    Transcript,
    TranscriptPayload,
    TurnContextPayload,
    TurnPhase,
)

logger = get_logger(__name__)


class TurnSteps:
    """Runs one turn's steps against the agent and the speech service.

    Args:
        agent: The agent backend to send user text to.
        speech: The speech service.
        channel: Every watching page.
        redactor: The gate applied to the reply as it streams.
        sessions: Which voice session the agent is asked in.
        briefing: Builds the agent's request from the user's words.
    """

    def __init__(
        self,
        agent: TurnAgent,
        speech: TurnSpeech,
        channel: TurnChannel,
        redactor: Redactor,
        *,
        sessions: SessionKeys,
        briefing: Briefing,
    ) -> None:
        self._agent = agent
        self._speech = speech
        self._channel = channel
        self._redactor = redactor
        self._sessions = sessions
        self._briefing = briefing
        self._run_key = sessions.current
        self._agent_running = False

    async def text_turn(
        self, progress: TurnProgress, text: str, context: TurnContextPayload
    ) -> None:
        """Ask the agent `text`, then speak its reply."""
        await self._speak(progress, await self._run_agent(progress, text, context))

    async def voice_turn(
        self, progress: TurnProgress, audio: bytes, mime: str, context: TurnContextPayload
    ) -> None:
        """Transcribe the recording, show what was heard, then run it as text."""
        text = await self._transcribe(progress, audio, mime)
        transcript = Transcript(turn=progress.turn, payload=TranscriptPayload(text=text))
        await self._channel.send(transcript)
        await self.text_turn(progress, text, context)

    async def abort_agent(self) -> None:
        """Ask the backend to stop the agent's run, if one is going."""
        if not self._agent_running:
            return
        try:
            await self._agent.abort(self._run_key)
        except (AgentError, OperationTimeoutError) as error:
            logger.warning("bridge.turn.abort.failed", extra=log_fields(error=type(error).__name__))

    @traced
    async def _transcribe(self, progress: TurnProgress, audio: bytes, mime: str) -> str:
        await progress.announce(TurnPhase.TRANSCRIBING)
        text = await transcribe_recording(self._speech, audio, mime)
        progress.mark("transcribed")
        return text

    @traced
    async def _run_agent(
        self, progress: TurnProgress, text: str, context: TurnContextPayload
    ) -> str:
        await progress.announce(TurnPhase.AGENT_RUNNING)
        self._agent_running = True
        request = await self._briefing.request(text, context)
        progress.mark("agent_sent")
        self._run_key = self._sessions.current
        try:
            return await relay_reply(
                self._agent.send(self._run_key, request),
                turn=progress.turn,
                channel=self._channel,
                redactor=self._redactor,
                on_tools=lambda: progress.announce(TurnPhase.AGENT_RUNNING, TOOLS_LABEL),
                mark=progress.mark,
            )
        except (AgentError, OperationTimeoutError) as error:
            raise TurnError(
                ErrorCode.AGENT_UNAVAILABLE, "The agent is unreachable. Try again.", retryable=True
            ) from error
        finally:
            self._agent_running = False

    @traced
    async def _speak(self, progress: TurnProgress, text: str) -> None:
        if not text.strip():
            return
        await progress.announce(TurnPhase.SYNTHESIZING)
        spoken = await speak_reply(
            self._speech, self._channel, progress.turn, text, mark=progress.mark
        )
        if not spoken:
            logger.info("bridge.turn.silent", extra=log_fields(turn=progress.turn))
            progress.end("silent")
