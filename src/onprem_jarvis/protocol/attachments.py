"""Binary attachment frames: a file's bytes on their way to the bridge.

Framed exactly as audio is (`onprem_jarvis.protocol.framing`), and told apart
from it by the header's `kind`. The header carries an id and a sequence number
and nothing else: the file's name and type were declared in the
`attachment.offer` control message, so the binary frames carry no user content
at all, and a log or a relay can handle them without going near what the file
is (docs/plans/completed/plan-attachments.md).

The id is **issued by the bridge**, not chosen by the client. It is the whole
of a client's say in which file a chunk belongs to, so there is no
client-supplied path anywhere on this route and nothing to traverse.
"""

from __future__ import annotations

from typing import Annotated, Final, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from onprem_jarvis.core.exceptions import ProtocolError
from onprem_jarvis.protocol.base import first_problem
from onprem_jarvis.protocol.framing import (
    DEFAULT_KIND,
    encode_frame,
    peek_field,
    split_frame,
)

#: What `kind` an attachment frame's header says.
ATTACHMENT_KIND: Final = "attachment"
#: This frame's name in error messages.
_WHAT: Final = "Attachment"

#: An id as the bridge issues them: URL-safe, opaque, and long enough not to
#: be guessed by a client that wants someone else's upload.
AttachmentId: TypeAlias = Annotated[
    str, StringConstraints(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
]


class AttachmentHeader(BaseModel):
    """Routing and sequencing for one chunk of one attachment.

    Attributes:
        kind: Always `attachment`; it is what tells a receiver which decoder
            to use.
        id: The upload this chunk belongs to, as the bridge issued it.
        seq: Position within the upload, from zero. Receivers order by this,
            never by arrival order.
        final: True on the last chunk, which may carry no bytes.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["attachment"] = ATTACHMENT_KIND
    id: AttachmentId
    seq: int = Field(ge=0)
    final: bool = False


def encode_attachment_frame(
    header: AttachmentHeader, payload: bytes, *, max_header_bytes: int | None = None
) -> bytes:
    """Build a binary attachment frame.

    Nothing is left out of the header: `kind` is this frame's only
    discriminator, so it goes on the wire even though it never varies.

    Args:
        header: Routing and sequencing for this chunk.
        payload: Raw file bytes, passed through untouched.
        max_header_bytes: Override the header limit; for tests.

    Returns:
        The framed bytes, ready to send on a WebSocket binary frame.

    Raises:
        ProtocolError: The encoded header exceeds the limit.
    """
    limits = {} if max_header_bytes is None else {"max_header_bytes": max_header_bytes}
    return encode_frame(header.model_dump_json().encode("utf-8"), payload, what=_WHAT, **limits)


def decode_attachment_frame(frame: bytes) -> tuple[AttachmentHeader, bytes]:
    """Split a binary attachment frame into its header and payload.

    Args:
        frame: The bytes received on a WebSocket binary frame.

    Returns:
        The validated header and the raw file bytes, which may be empty on a
        final frame.

    Raises:
        ProtocolError: The frame was truncated, the declared header length was
            implausible, or the header failed validation — an audio frame
            included, which says no `kind` and carries a `turn` this header
            forbids.
    """
    raw_header, payload = split_frame(frame, what=_WHAT)
    try:
        header = AttachmentHeader.model_validate_json(raw_header)
    except ValidationError as error:
        # pydantic reports malformed JSON here too, as `Invalid JSON`.
        raise ProtocolError(
            f"{_WHAT} frame header failed validation: {first_problem(error)}."
        ) from error
    return header, payload


def peek_kind(frame: bytes) -> str:
    """What a binary frame carries: `audio`, `attachment`, or something newer.

    Args:
        frame: The bytes received on a WebSocket binary frame.

    Returns:
        The header's `kind`, or `audio` where there is none — audio was the
        only binary frame before attachments, so it sends none.

    Raises:
        ProtocolError: The frame could not be framed or its header was not a
            JSON object.
    """
    return peek_field(frame, "kind", what="Binary", default=DEFAULT_KIND)
