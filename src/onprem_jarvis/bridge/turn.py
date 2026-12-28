"""The turn state machine — the only module that sequences the others.

Rules (spec § bridge): one turn at a time, and a new turn aborts the in-flight
one; STT failure returns to idle with a retryable error; abort propagates to
the agent backend. The steps inside a turn, and why the text always comes before
the speech, are `turn_steps`.

One controller per bridge: a turn carries on when its page goes away.
Only a new turn, abort, End session or bridge shutdown ends one early.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Coroutine
from typing import Any, Protocol

from onprem_jarvis.bridge.audio_buffer import MAX_RECORDING_BYTES, AudioBuffer, AudioTooLargeError
from onprem_jarvis.bridge.timeline import TurnTimeline
from onprem_jarvis.bridge.turn_ports import SessionKeys, TurnChannel, TurnError
from onprem_jarvis.bridge.turn_progress import TurnProgress
from onprem_jarvis.bridge.turn_status import PHASE_LABELS, error_message
from onprem_jarvis.bridge.turn_steps import TurnSteps
from onprem_jarvis.core.correlation import correlation_scope
from onprem_jarvis.core.exceptions import ProtocolError
from onprem_jarvis.core.observability import get_logger, log_fields, traced
from onprem_jarvis.protocol import (
    AudioHeader,
    ErrorCode,
    TurnBegin,
    TurnContextPayload,
    TurnMode,
    TurnPhase,
)

logger = get_logger(__name__)


class SessionUploads(Protocol):
    """The slice of `AttachmentStore` End session needs."""

    def forget_session(self, session: str) -> None:
        """Delete every upload of `session`, finished or not."""


class TurnController:
    """Runs the bridge's turns, one at a time, whichever page started them.

    Args:
        steps: What a turn does once started: hear, ask the agent, speak.
        channel: Every watching page, and the latest turn's record.
        sessions: Which voice session turns go to; End session rotates it.
        attachments: The uploads of the session being left, deleted on End
            session; `None` when this bridge takes no attachments.
        max_recording_bytes: Size cap for one voice recording.
    """

    def __init__(
        self,
        steps: TurnSteps,
        channel: TurnChannel,
        *,
        sessions: SessionKeys,
        attachments: SessionUploads | None = None,
        max_recording_bytes: int = MAX_RECORDING_BYTES,
    ) -> None:
        self._steps = steps
        self._channel = channel
        self._sessions = sessions
        self._attachments = attachments
        self._max_recording_bytes = max_recording_bytes
        self._context = TurnContextPayload()
        self._progress: TurnProgress | None = None
        self._buffer: AudioBuffer | None = None
        self._task: asyncio.Task[None] | None = None

    @property
    def phase(self) -> TurnPhase:
        """The latest turn's phase; idle before the first."""
        return self._progress.phase if self._progress else TurnPhase.IDLE

    @traced
    async def begin(self, message: TurnBegin) -> None:
        """Start a turn, aborting any turn already in flight."""
        turn = message.turn
        if turn is None:
            await self._send_error(
                None, TurnError(ErrorCode.PROTOCOL, "turn.begin needs a turn id.", retryable=False)
            )
            return
        await self._cancel_current()
        self._context = message.payload.context
        mode = message.payload.mode
        logger.info("bridge.turn.began", extra=log_fields(turn=turn, mode=str(mode)))
        if mode is TurnMode.VOICE:
            progress = self._progress = self._new_progress(turn, "voice")
            self._buffer = AudioBuffer(turn, max_bytes=self._max_recording_bytes)
            await self._record(turn, TurnPhase.RECEIVING_AUDIO, heard=None)
            await progress.announce(TurnPhase.RECEIVING_AUDIO)
            return
        text = (message.payload.text or "").strip()
        if not text:
            await self._send_error(
                turn, TurnError(ErrorCode.PROTOCOL, "A text turn needs text.", retryable=False)
            )
            return
        progress = self._progress = self._new_progress(turn, "text")
        await self._record(turn, TurnPhase.AGENT_RUNNING, heard=text)
        self._start(progress, self._steps.text_turn(progress, text, self._context))

    @traced
    async def new_session(self) -> None:
        """Stop any turn in flight and move to a fresh agent conversation.

        The files attached to the old conversation go with it. They were
        uploaded to ask about something in a conversation that is over, and
        leaving them would leave the user's own files on the machine.
        """
        await self._cancel_current()
        leaving = self._sessions.current
        self._sessions.rotate()
        if self._attachments is not None:
            self._attachments.forget_session(leaving)
        await self._channel.session_ended()

    @traced
    async def receive_audio(self, header: AudioHeader, payload: bytes) -> None:
        """Accept one chunk of the current voice turn's recording."""
        buffer, progress = self._buffer, self._progress
        if buffer is None or progress is None or header.turn != buffer.turn:
            logger.warning(
                "bridge.turn.audio.ignored", extra=log_fields(turn=header.turn, seq=header.seq)
            )
            return
        try:
            buffer.add(header, payload)
        except ProtocolError as error:
            self._buffer = None
            code = (
                ErrorCode.AUDIO_TOO_LARGE
                if isinstance(error, AudioTooLargeError)
                else ErrorCode.PROTOCOL
            )
            progress.end(code)
            await self._send_error(buffer.turn, TurnError(code, str(error), retryable=False))
            await progress.announce(TurnPhase.IDLE)
            return
        if buffer.complete:
            self._buffer = None
            progress.mark("audio_received")
            work = self._steps.voice_turn(progress, buffer.audio(), buffer.mime, self._context)
            self._start(progress, work)

    @traced
    async def abort(self, turn: str | None) -> None:
        """Abandon the in-flight turn, stopping agent work. No-op when idle."""
        progress = self._progress
        current = progress.turn if progress else None
        busy = self._buffer is not None or (self._task is not None and not self._task.done())
        if progress is None or not busy or (turn is not None and turn != current):
            logger.info("bridge.turn.abort.ignored", extra=log_fields(turn=turn, current=current))
            return
        await self._cancel_current()
        await progress.announce(TurnPhase.IDLE)

    @traced
    async def drop_recording(self, turn: str) -> None:
        """Drop `turn`'s recording if still coming in: its page, its only source, left."""
        buffer, progress = self._buffer, self._progress
        if buffer is None or progress is None or buffer.turn != turn:
            return
        self._buffer = None
        logger.info("bridge.turn.recording.dropped", extra=log_fields(turn=turn))
        progress.end("recording_dropped")
        await progress.announce(TurnPhase.IDLE)

    async def shutdown(self) -> None:
        """Abort whatever is in flight; the bridge is stopping."""
        await self._cancel_current()

    async def wait(self) -> None:
        """Wait for the in-flight turn, if any, to finish."""
        if self._task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    def _new_progress(self, turn: str, mode: str) -> TurnProgress:
        return TurnProgress(TurnTimeline(turn, mode), self._channel)

    def _start(self, progress: TurnProgress, work: Coroutine[Any, Any, None]) -> None:
        with correlation_scope(progress.timeline.correlation_id):
            self._task = asyncio.create_task(self._guard(progress, work))

    async def _guard(self, progress: TurnProgress, work: Coroutine[Any, Any, None]) -> None:
        turn = progress.turn
        try:
            await work
        except TurnError as error:
            progress.timeline.outcome = error.code
            await self._send_error(turn, error)
        except Exception as error:
            logger.exception("bridge.turn.failed", extra=log_fields(turn=turn))
            await self._send_error(
                turn,
                TurnError(
                    ErrorCode.INTERNAL, f"Bridge error: {type(error).__name__}.", retryable=True
                ),
            )
        await progress.announce(TurnPhase.IDLE)
        logger.info("bridge.turn.completed", extra=log_fields(turn=turn))
        progress.end()

    async def _cancel_current(self) -> None:
        self._buffer = None
        progress, task = self._progress, self._task
        if task is None or task.done():
            if progress is not None:
                progress.end("cancelled")
            return
        await self._steps.abort_agent()
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        turn = None
        if progress is not None:
            turn = progress.turn
            progress.settle()
            progress.end("cancelled")
        logger.info("bridge.turn.cancelled", extra=log_fields(turn=turn))

    async def _record(self, turn: str, phase: TurnPhase, *, heard: str | None) -> None:
        await self._channel.turn_began(
            turn,
            session=self._sessions.current,
            phase=phase,
            label=PHASE_LABELS[phase],
            context=self._context,
            heard=heard,
        )

    async def _send_error(self, turn: str | None, error: TurnError) -> None:
        logger.warning("bridge.turn.error.sent", extra=log_fields(turn=turn, code=error.code))
        await self._channel.send(error_message(turn, error))
