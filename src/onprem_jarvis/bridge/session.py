"""One browser connection: answer `hello`, route frames to the turn controller.

Knows the wire protocol but not the transport, so it is tested with a plain
async iterator standing in for the WebSocket.

The turn controller is the bridge's, shared by every connection. At `hello`
the page joins the turn audience, greeted with the latest turn's record; when
the connection closes it leaves, and any turn it started carries on. Only a
recording it was still sending is dropped, as the rest can never arrive.
"""

from __future__ import annotations

from collections.abc import AsyncIterable, Awaitable, Callable
from typing import Any, Final, Protocol, TypeVar

from pydantic import BaseModel

from onprem_jarvis.bridge.attachment_uploads import AttachmentUploads
from onprem_jarvis.bridge.channel import BrowserChannel, FrameSink
from onprem_jarvis.bridge.client_log import ClientLogRelay, identity_fields
from onprem_jarvis.bridge.file_sync import FilesFollower
from onprem_jarvis.bridge.session_liveness import SessionLiveness
from onprem_jarvis.bridge.skills import SkillCatalog, answer_skills_list
from onprem_jarvis.bridge.turn_audience import Greeting
from onprem_jarvis.bridge.turn_ports import SpeechSegment
from onprem_jarvis.bridge.turn_speech import replay_reply
from onprem_jarvis.core.exceptions import ProtocolError, ProtocolVersionError
from onprem_jarvis.core.observability import get_logger, log_fields, traced
from onprem_jarvis.protocol import (
    ATTACHMENT_KIND,
    DEFAULT_KIND,
    PROTOCOL_VERSION,
    AttachmentOffer,
    AudioHeader,
    CapabilitiesPayload,
    ClientLog,
    Error,
    ErrorCode,
    ErrorPayload,
    FilesSync,
    Hello,
    HelloAck,
    HelloAckPayload,
    ReplyReplay,
    SessionNew,
    SkillsList,
    TurnAbort,
    TurnBegin,
    TurnMode,
    TurnRecordPayload,
    decode_attachment_frame,
    decode_audio_frame,
    parse,
    peek_kind,
)

logger = get_logger(__name__)

_M = TypeVar("_M", bound=BaseModel)
#: Handles one kind of browser message.
_Handler = Callable[[Any], Awaitable[None]]

REPLAY_UNAVAILABLE: Final = ErrorPayload(
    code=ErrorCode.REPLAY_UNAVAILABLE,
    message="That reply's audio is no longer kept; its text is in the transcript.",
)


class TurnHandler(Protocol):
    """The slice of `TurnController` a session drives."""

    async def begin(self, message: TurnBegin) -> None:
        """Start a turn."""

    async def receive_audio(self, header: AudioHeader, payload: bytes) -> None:
        """Accept one audio chunk."""

    async def abort(self, turn: str | None) -> None:
        """Abort the in-flight turn."""

    async def new_session(self) -> None:
        """Abort any turn and move to a fresh agent conversation."""

    async def drop_recording(self, turn: str) -> None:
        """Drop `turn`'s recording if it is still coming in."""


class Audience(Protocol):
    """The slice of `TurnAudience` a session needs."""

    async def join(self, sink: FrameSink, greet: Greeting) -> None:
        """Greet the page with the latest turn's record, then send it turn frames."""

    def leave(self, sink: FrameSink) -> None:
        """Stop sending turn frames to the page."""


class Replies(Protocol):
    """The slice of `LastReply` a session needs."""

    def segments(self, turn: str) -> list[SpeechSegment]:
        """`turn`'s kept sentences, in order; none if it is not the reply kept."""


class BrowserSession:
    """Serves one browser connection until it closes.

    Each message type the browser may send has one handler, registered in
    `__init__`; an optional feature's handler is registered only when the
    bridge offers it, so its message is refused otherwise.

    Args:
        socket: Inbound frames, text or binary, ending when the socket closes.
        turns: The bridge's turn controller.
        channel: Where replies to this browser go.
        sink: This browser's connection, which `channel` writes to; it joins
            `audience` to hear the bridge's turns.
        audience: Every page watching the bridge's turns.
        replies: The latest reply's audio, for `reply.replay`.
        liveness: This connection's heartbeat and readiness recheck; it
            reports readiness for `hello.ack`.
        client_log: Where `client.log` events go; one per connection, so each
            browser has its own rate limit.
        skills: Answers `skills.list`; `None` refuses it.
        files: Keeps this browser's Files tab current; `None` refuses
            `files.sync`.
        uploads: Takes this browser's attachments; `None` refuses
            `attachment.offer` and every attachment frame, which is what a
            bridge with no `BRIDGE_ATTACHMENT_ROOT` does.
        vault_root: The Obsidian vault's folder, told to the page in
            `hello.ack`; `None` when there is none.
        capabilities: What the agent offers beyond text turns, told to the
            page in `hello.ack` so it can hide what it cannot use; `None`
            promises nothing and leaves a client's own assumption alone.
        max_attachment_bytes: This bridge's per-file attachment limit, told to
            the page so it can refuse a file by name before sending it;
            `None` when this bridge takes no attachments.
    """

    def __init__(
        self,
        socket: AsyncIterable[str | bytes],
        turns: TurnHandler,
        channel: BrowserChannel,
        *,
        sink: FrameSink,
        audience: Audience,
        replies: Replies,
        liveness: SessionLiveness,
        client_log: ClientLogRelay,
        skills: SkillCatalog | None = None,
        files: FilesFollower | None = None,
        uploads: AttachmentUploads | None = None,
        vault_root: str | None = None,
        capabilities: CapabilitiesPayload | None = None,
        max_attachment_bytes: int | None = None,
    ) -> None:
        self._socket = socket
        self._turns = turns
        self._channel = channel
        self._sink = sink
        self._audience = audience
        self._replies = replies
        self._liveness = liveness
        self._client_log = client_log
        self._files = files
        self._uploads = uploads
        self._vault_root = vault_root
        self._capabilities = capabilities
        self._max_attachment_bytes = max_attachment_bytes
        self._joined = False
        self._recording: str | None = None
        self._handlers: dict[type[BaseModel], _Handler] = {}
        self._on(Hello, self._hello)
        self._on(TurnBegin, self._begin)
        self._on(TurnAbort, lambda message: turns.abort(message.turn))
        self._on(ReplyReplay, lambda message: self._replay(message.turn))
        self._on(SessionNew, lambda _: turns.new_session())
        self._on(ClientLog, lambda message: _record(client_log, message))
        if skills is not None:
            self._on(SkillsList, lambda _: answer_skills_list(skills, channel))
        if files is not None:
            self._on(FilesSync, lambda message: files.sync(message.payload))
        if uploads is not None:
            self._on(AttachmentOffer, uploads.offer)

    @traced
    async def run(self) -> None:
        """Handle frames until the socket closes, then leave the audience."""
        logger.info("bridge.session.opened")
        frames = 0
        try:
            async for frame in self._socket:
                frames += 1
                try:
                    await self._handle(frame)
                except ProtocolVersionError as error:
                    await self._reject(ErrorCode.VERSION, str(error), error.peer_version)
                except ProtocolError as error:
                    await self._reject(ErrorCode.PROTOCOL, str(error))
        finally:
            await self._liveness.close()
            if self._files is not None:
                self._files.close()
            self._audience.leave(self._sink)
            if self._recording is not None:
                await self._turns.drop_recording(self._recording)
            logger.info("bridge.session.closed", extra=log_fields(frames=frames))

    def _on(self, kind: type[_M], handler: Callable[[_M], Awaitable[None]]) -> None:
        self._handlers[kind] = handler

    async def _handle(self, frame: str | bytes) -> None:
        if isinstance(frame, bytes):
            await self._handle_binary(frame)
            return
        message = parse(frame)
        handler = self._handlers.get(type(message))
        if handler is None:
            raise ProtocolError(f"The browser may not send '{message.type}'.")
        await handler(message)

    async def _handle_binary(self, frame: bytes) -> None:
        """Route one binary frame by the kind its header declares.

        Audio says no kind, which is what every peer sent before attachments
        existed. Anything else is named, and a kind this bridge does not know
        is refused rather than guessed at: reading a file as audio would play
        it (`onprem_jarvis.protocol.framing`).

        Raises:
            ProtocolError: The frame is malformed, or of a kind this bridge
                cannot take.
        """
        kind = peek_kind(frame)
        if kind == ATTACHMENT_KIND:
            if self._uploads is None:
                raise ProtocolError(
                    "This bridge takes no attachments: it has no BRIDGE_ATTACHMENT_ROOT."
                )
            await self._uploads.receive(*decode_attachment_frame(frame))
            return
        if kind != DEFAULT_KIND:
            raise ProtocolError(f"The browser may not send a '{kind}' binary frame.")
        await self._turns.receive_audio(*decode_audio_frame(frame))

    async def _hello(self, message: Hello) -> None:
        if message.payload.v != PROTOCOL_VERSION:
            await self._reject(
                ErrorCode.VERSION,
                f"Browser speaks protocol v{message.payload.v}; bridge speaks "
                f"v{PROTOCOL_VERSION}. Reload the page.",
            )
            return
        # Which client this connection is, for `bridge.session.hello` and for
        # every `bridge.client.*` line it goes on to log (v12).
        identity = identity_fields(message.payload)
        self._client_log.identify(message.payload)
        ready = await self._liveness.check()
        logger.info("bridge.session.hello", extra=log_fields(ready=ready, **identity))

        async def greet(turn: TurnRecordPayload | None) -> None:
            payload = HelloAckPayload(
                ready=ready,
                turn=turn,
                vault_root=self._vault_root,
                capabilities=self._capabilities,
                max_attachment_bytes=self._max_attachment_bytes,
            )
            await self._channel.send(HelloAck(payload=payload))

        if self._joined:
            await greet(None)
        else:
            await self._audience.join(self._sink, greet)
            self._joined = True
        self._liveness.follow(ready)

    async def _begin(self, message: TurnBegin) -> None:
        voice = message.payload.mode is TurnMode.VOICE
        self._recording = message.turn if voice else None
        await self._turns.begin(message)

    async def _replay(self, turn: str | None) -> None:
        if turn is None:
            raise ProtocolError("reply.replay needs the turn whose reply to play.")
        if await replay_reply(self._channel, turn, self._replies.segments(turn)) == 0:
            logger.info("bridge.session.replay.unavailable", extra=log_fields(turn=turn))
            await self._channel.send(Error(turn=turn, payload=REPLAY_UNAVAILABLE))

    async def _reject(self, code: ErrorCode, message: str, peer_version: int | None = None) -> None:
        """Tell the page why its frame was refused, and leave the reason in the log.

        The reason is logged because the code alone cannot be diagnosed: it
        says a frame was bad without saying which field or which version, and
        protocol messages name fields and versions only, never user content.

        Args:
            code: The error code the page receives.
            message: What was wrong, for the page and the log.
            peer_version: The version the page declared, for a mismatch.
        """
        logger.warning(
            "bridge.session.frame.rejected",
            extra=log_fields(code=code, reason=message, peer_version=peer_version),
        )
        await self._channel.send(Error(payload=ErrorPayload(code=code, message=message)))


async def _record(relay: ClientLogRelay, message: ClientLog) -> None:
    relay.record(message)
