"""Every control message as one union, and the only way in and out of the wire.

`parse` validates an incoming frame against the union of envelopes in
`onprem_jarvis.protocol.messages`; `serialize` renders one. Split from `messages` so
each stays readable; together they are the contract.
"""

from __future__ import annotations

import json
from typing import Annotated, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from onprem_jarvis.core.exceptions import ProtocolError, ProtocolVersionError
from onprem_jarvis.protocol.base import first_problem
from onprem_jarvis.protocol.messages import (
    PROTOCOL_VERSION,
    AttachmentAccepted,
    AttachmentOffer,
    AttachmentRefused,
    AttachmentStored,
    ClientLog,
    Error,
    FilesDelta,
    FilesSnapshot,
    FilesSync,
    Heartbeat,
    Hello,
    HelloAck,
    ReplyDelta,
    ReplyFinal,
    ReplyReplay,
    ReplySegment,
    SessionNew,
    Skills,
    SkillsList,
    Status,
    Transcript,
    TurnAbort,
    TurnBegin,
)

_AnyMessage: TypeAlias = (
    Hello
    | HelloAck
    | TurnBegin
    | TurnAbort
    | ReplyReplay
    | Transcript
    | ReplyDelta
    | ReplyFinal
    | ReplySegment
    | Status
    | Error
    | ClientLog
    | SessionNew
    | SkillsList
    | Skills
    | FilesSync
    | FilesSnapshot
    | FilesDelta
    | Heartbeat
    | AttachmentOffer
    | AttachmentAccepted
    | AttachmentStored
    | AttachmentRefused
)

Message: TypeAlias = Annotated[_AnyMessage, Field(discriminator="type")]


class _MessageAdapter(BaseModel):
    """Wrapper that lets pydantic validate the discriminated union."""

    model_config = ConfigDict(frozen=True)

    message: Message


def parse(raw: str | bytes) -> Message:
    """Validate an incoming control frame.

    Never trust the wire: this is the only way a message should enter either
    process.

    Args:
        raw: The frame body, JSON text or UTF-8 bytes.

    Returns:
        The validated, immutable message.

    Raises:
        ProtocolError: The frame was not JSON, had an unknown or missing
            `type`, declared a different protocol version, or had a payload
            that did not match its type. The message names the offending
            field so a caller can log something actionable.
    """
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
    try:
        return _MessageAdapter.model_validate_json(f'{{"message":{text}}}').message
    except ValidationError as error:
        # ValidationError is itself a ValueError, and pydantic raises it for
        # malformed JSON too, so there is no second branch to catch: a frame
        # that is not JSON arrives here as a `json_invalid` error.
        raise _rejection(text, error) from error


def _rejection(text: str, error: ValidationError) -> ProtocolError:
    """Explain a frame that failed validation, telling a mismatch from a defect.

    The version is read back only once validation has already failed, so the
    cost is paid by bad frames and never by good ones.

    Args:
        text: The frame body, for reading back the version it declared.
        error: What pydantic objected to.

    Returns:
        A `ProtocolVersionError` if the frame declared a version that is not
        ours, else a `ProtocolError` naming the first offending field.
    """
    declared = _declared_version(text)
    if declared is not None and declared != PROTOCOL_VERSION:
        return ProtocolVersionError(declared, PROTOCOL_VERSION)
    return ProtocolError(
        f"Rejected a control frame: {error.error_count()} problem(s). "
        f"First: {first_problem(error)}. "
        f"This process speaks protocol v{PROTOCOL_VERSION}."
    )


def _declared_version(text: str) -> int | None:
    """The `v` a frame declared, or None if it did not declare a readable one."""
    try:
        frame = json.loads(text)
    except ValueError:
        return None
    if not isinstance(frame, dict):
        return None
    declared = frame.get("v")
    # bool is an int in Python, and `"v": true` is a malformed frame, not a version.
    if isinstance(declared, bool) or not isinstance(declared, int):
        return None
    return declared


def serialize(message: Message) -> str:
    """Render a message as a JSON frame body.

    Args:
        message: Any protocol message.

    Returns:
        Compact JSON, with unset optional envelope fields omitted.
    """
    return message.model_dump_json(exclude_none=True)
