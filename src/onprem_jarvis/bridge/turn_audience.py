"""Every page watching the bridge's turns: the turn's channel.

The bridge owns its turns, not the connection that started one. A turn's
frames go to every page watching (none, one, or the phone and the laptop
both), and with nobody watching they go nowhere and nothing waits for them.
Each frame is also folded into the latest turn's record, so a page that comes
back is told what it missed, and the spoken reply is kept so it can play it
(docs/plans/completed/plan-persistent-turns.md).

One lock covers the record and the sending. A page joins by being greeted
with the record and then added, inside that lock, so a frame is either in the
record it was greeted with or delivered after the greeting, never both and
never neither.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Protocol, TypeAlias

from onprem_jarvis.bridge.channel import TTS_CHUNK_BYTES, FrameSink, ReplyAudio, redact_message
from onprem_jarvis.bridge.exceptions import BrowserDisconnectedError, HistoryError
from onprem_jarvis.bridge.last_reply import LastReply
from onprem_jarvis.bridge.redaction import Redactor
from onprem_jarvis.bridge.turn_record import TurnRecorder
from onprem_jarvis.core.observability import get_logger, log_fields
from onprem_jarvis.protocol import (
    Message,
    ReplySegment,
    Status,
    TurnContextPayload,
    TurnPhase,
    TurnRecordPayload,
    serialize,
)

logger = get_logger(__name__)

#: Sends a joining page its `hello.ack`, carrying the latest turn's record.
Greeting: TypeAlias = Callable[[TurnRecordPayload | None], Awaitable[None]]


class TurnLog(Protocol):
    """Where finished turns are kept: `TurnHistory`."""

    def save(self, session_key: str, record: TurnRecordPayload) -> None:
        """Save or update one turn."""


class TurnAudience:
    """Sends turn frames to every watching page and keeps the latest turn's record.

    Satisfies `TurnChannel`, so the turn controller sends through it exactly
    as it would to one browser.

    Args:
        redactor: The gate applied to every outbound string, and to typed text
            before it is recorded.
        recorder: Keeps the latest turn's record.
        last_reply: Keeps the latest turn's spoken sentences.
        history: Where each turn is saved once it ends, is replaced by the
            next, or End session forgets it; `None` keeps no history.
        audio_chunk_bytes: Payload size of each `tts.chunk` frame.
    """

    def __init__(
        self,
        redactor: Redactor,
        recorder: TurnRecorder,
        last_reply: LastReply,
        *,
        history: TurnLog | None = None,
        audio_chunk_bytes: int = TTS_CHUNK_BYTES,
    ) -> None:
        self._redactor = redactor
        self._recorder = recorder
        self._last_reply = last_reply
        self._history = history
        self._chunk_bytes = audio_chunk_bytes
        self._sinks: list[FrameSink] = []
        self._lock = asyncio.Lock()
        self._frames = _FanOut(self)

    @property
    def record(self) -> TurnRecordPayload | None:
        """The latest turn as it stands, or `None`."""
        return self._recorder.record

    @property
    def watching(self) -> int:
        """How many pages are watching."""
        return len(self._sinks)

    async def join(self, sink: FrameSink, greet: Greeting) -> None:
        """Greet a page with the latest turn's record, then send it every frame after.

        Raises:
            BrowserDisconnectedError: The page left while being greeted; it is
                not joined.
        """
        async with self._lock:
            await greet(self._recorder.record)
            self._sinks.append(sink)
        logger.info("bridge.audience.joined", extra=log_fields(watching=self.watching))

    def leave(self, sink: FrameSink) -> None:
        """Stop sending to a page. A page that already left is ignored."""
        if sink in self._sinks:
            self._sinks.remove(sink)
            logger.info("bridge.audience.left", extra=log_fields(watching=self.watching))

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
        """Start the record of a new turn; `heard` is typed text, if any."""
        async with self._lock:
            self._save()
            self._recorder.begin(
                turn,
                session=session,
                phase=phase,
                label=label,
                context=context,
                heard=None if heard is None else self._redactor.redact(heard),
            )
            self._last_reply.begin(turn)

    async def session_ended(self) -> None:
        """Forget the latest turn: End session moved to a fresh conversation."""
        async with self._lock:
            self._save()
            self._recorder.clear()
            self._last_reply.clear()

    async def send(self, message: Message) -> None:
        """Redact one control message, record it, and send it to every watching page."""
        async with self._lock:
            redacted = redact_message(message, self._redactor)
            self._recorder.apply(redacted)
            if self._ends_the_turn(redacted):
                self._save()
            if isinstance(redacted, ReplySegment) and redacted.turn is not None:
                self._last_reply.caption(
                    redacted.turn, redacted.payload.segment, redacted.payload.text
                )
            await self._send_all(serialize(redacted))

    def reply_audio(self, turn: str) -> _KeptReplyAudio:
        """A sender for `turn`'s spoken reply, to every watching page, keeping it."""
        audio = ReplyAudio(self._frames, turn, chunk_bytes=self._chunk_bytes)
        return _KeptReplyAudio(audio, self._last_reply, turn)

    async def send_frame(self, frame: str | bytes) -> None:
        """Send one raw frame to every watching page: the reply audio's path."""
        async with self._lock:
            await self._send_all(frame)

    def _ends_the_turn(self, message: Message) -> bool:
        record = self._recorder.record
        return (
            isinstance(message, Status)
            and message.payload.phase is TurnPhase.IDLE
            and record is not None
            and message.turn == record.turn
        )

    def _save(self) -> None:
        record, session = self._recorder.record, self._recorder.session
        if self._history is None or record is None or session is None:
            return
        try:
            self._history.save(session, record)
        except HistoryError:
            # The history is a convenience; the turn and its page go on without it.
            logger.exception("bridge.history.save.failed", extra=log_fields(turn=record.turn))

    async def _send_all(self, frame: str | bytes) -> None:
        for sink in list(self._sinks):
            try:
                await sink.send(frame)
            except BrowserDisconnectedError:
                self._sinks.remove(sink)
                logger.info("bridge.audience.dropped", extra=log_fields(watching=self.watching))


class _FanOut:
    """`FrameSink` over the whole audience, for `ReplyAudio`."""

    def __init__(self, audience: TurnAudience) -> None:
        self._audience = audience

    async def send(self, frame: str | bytes) -> None:
        await self._audience.send_frame(frame)


class _KeptReplyAudio:
    """`ReplyAudio` that also keeps each sentence for a later replay."""

    def __init__(self, audio: ReplyAudio, last_reply: LastReply, turn: str) -> None:
        self._audio = audio
        self._last_reply = last_reply
        self._turn = turn

    @property
    def segments(self) -> int:
        return self._audio.segments

    async def send_segment(self, audio: bytes) -> int:
        self._last_reply.keep(self._turn, audio)
        return await self._audio.send_segment(audio)

    async def end(self) -> None:
        await self._audio.end()
