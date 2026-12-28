"""One browser connection's uploads: offer, chunks, stored.

The exchange is in `docs/design/design-client-protocol.md`. The shape worth
noting here is that there are **two kinds of no**:

- `AttachmentRefusedError` means the client did everything right and the
  answer is still no — the file is too large, or there is no room. It becomes
  an `attachment.refused` frame naming that one file, and the connection
  carries on. It is not an `error` frame, because an error is about the
  connection or the turn: a client that could not tell which upload was
  refused could only give up on all of them.
- `ProtocolError` means the client broke the contract: a chunk for an upload
  that does not exist, or out of order. The session rejects the frame and
  logs it as a defect.

Telling them apart is what keeps a 25 MB file from reading like a bug.
"""

from __future__ import annotations

from typing import Protocol

from onprem_jarvis.bridge.attachment_store import AttachmentStore
from onprem_jarvis.bridge.exceptions import AttachmentRefusedError
from onprem_jarvis.core.observability import get_logger, log_fields, traced
from onprem_jarvis.protocol import (
    AttachmentAccepted,
    AttachmentAcceptedPayload,
    AttachmentHeader,
    AttachmentOffer,
    AttachmentRefused,
    AttachmentRefusedPayload,
    AttachmentStored,
    AttachmentStoredPayload,
    Message,
)

logger = get_logger(__name__)


class UploadChannel(Protocol):
    """The slice of `BrowserChannel` an upload needs."""

    async def send(self, message: Message) -> None:
        """Send one control frame to this browser."""


class SessionKeys(Protocol):
    """The slice of `VoiceSessions` an upload needs: which conversation it is in."""

    @property
    def current(self) -> str:
        """The key turns are sent to now."""


class AttachmentUploads:
    """Answers one connection's `attachment.offer` and its binary frames.

    Args:
        store: The bridge's attachment store, shared by every connection.
        channel: Where this browser's answers go.
        sessions: Which conversation an upload belongs to. Read when the file
            is offered, not when it is used: End session deletes the old
            conversation's files, so an upload must not follow the key into a
            new one.
    """

    def __init__(
        self, store: AttachmentStore, channel: UploadChannel, *, sessions: SessionKeys
    ) -> None:
        self._store = store
        self._channel = channel
        self._sessions = sessions
        # The client's own token for each upload in flight. Kept so a refusal
        # part way through sending still names the file the client picked,
        # which is the only name the client has for it.
        self._refs: dict[str, str] = {}

    @traced
    async def offer(self, message: AttachmentOffer) -> None:
        """Answer `attachment.offer`: accept the file, or say why not."""
        payload = message.payload
        try:
            accepted = self._store.offer(
                self._sessions.current, name=payload.name, declared_bytes=payload.bytes
            )
        except AttachmentRefusedError as refusal:
            await self._refuse(payload.ref, refusal)
            return
        self._refs[accepted.id] = payload.ref
        await self._channel.send(
            AttachmentAccepted(
                payload=AttachmentAcceptedPayload(
                    ref=payload.ref, id=accepted.id, chunk_bytes=accepted.chunk_bytes
                )
            )
        )

    @traced
    async def receive(self, header: AttachmentHeader, payload: bytes) -> None:
        """Write one chunk, and answer `attachment.stored` after the last.

        Only the last chunk is answered: progress is the client's own count of
        what it has sent, and a frame per chunk would be a frame per 256 KiB
        carrying no information the client does not already have.

        Raises:
            ProtocolError: The upload is unknown, finished, or the chunk is
                out of order.
        """
        try:
            self._store.write(header.id, header.seq, payload)
        except AttachmentRefusedError as refusal:
            await self._refuse(self._refs.pop(header.id, ""), refusal)
            return
        if not header.final:
            return
        stored = self._store.finish(header.id, final_seq=header.seq)
        self._refs.pop(header.id, None)
        await self._channel.send(
            AttachmentStored(
                payload=AttachmentStoredPayload(id=stored.id, name=stored.name, bytes=stored.bytes)
            )
        )

    async def _refuse(self, ref: str, refusal: AttachmentRefusedError) -> None:
        """Tell the page that one file will not be taken, and why.

        A refusal with no `ref` left to name cannot be addressed to a chip, so
        it is logged and dropped rather than sent as a frame the client would
        have to guess about. That needs a chunk for an upload whose offer this
        connection never saw, which `AttachmentStore.write` refuses first.
        """
        logger.info(
            "bridge.attachment.refused", extra=log_fields(reason=str(refusal), named=bool(ref))
        )
        if not ref:
            return
        await self._channel.send(
            AttachmentRefused(payload=AttachmentRefusedPayload(ref=ref, message=str(refusal)))
        )
