"""Binary audio frames.

Framed as `onprem_jarvis.protocol.framing` describes, which attachment frames
share. An audio header says no `kind`: audio was the only binary frame before
attachments existed, so this is the shape every deployed peer already sends
and expects.
"""

from __future__ import annotations

from typing import Annotated, Final, Literal, TypeAlias

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from onprem_jarvis.core.exceptions import ProtocolError
from onprem_jarvis.protocol.base import first_problem
from onprem_jarvis.protocol.framing import (
    DEFAULT_KIND,
    MAX_HEADER_BYTES,
    encode_frame,
    peek_field,
    split_frame,
)

#: `type/subtype` with optional parameters, and nothing that could break out of
#: a header: the bridge puts `mime` straight into a multipart `Content-Type`
#: when it posts a recording to the speech service.
_MEDIA_TYPE: Final = r"^[\w.+-]+/[\w.+-]+(;[^\r\n]*)?$"

#: The container and codec a sender produced, constrained to a media type.
MediaType: TypeAlias = Annotated[str, StringConstraints(pattern=_MEDIA_TYPE)]

#: This frame's name in error messages.
_WHAT: Final = "Audio"

__all__ = [
    "MAX_HEADER_BYTES",
    "AudioHeader",
    "MediaType",
    "decode_audio_frame",
    "encode_audio_frame",
    "peek_turn",
]


class AudioHeader(BaseModel):
    """Routing and sequencing for one audio chunk.

    Attributes:
        turn: The turn this chunk belongs to.
        seq: Position within the turn, starting at zero. Receivers order by
            this, never by arrival order.
        final: True on the last chunk of the turn.
        mime: The container and codec the sender actually produced, e.g.
            `audio/webm;codecs=opus` or `audio/mp4`. Senders must report what
            they have rather than what the receiver hopes for: iOS WebKit
            produces mp4/AAC, and Chrome on iOS is WebKit. Omitted for
            bridge-to-browser TTS frames, whose format is fixed by the spec.
        segment: Bridge to browser only: which spoken segment (about a
            sentence) this chunk belongs to, from zero. Each segment is a
            complete Ogg/Opus file, playable as soon as its chunks are in.
        segment_final: True on a segment's last chunk.

    The turn's last frame has `final` and no segment: it says no more
    segments are coming, and carries no audio.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: Excluded as a default when encoding, so the bytes on the wire are
    #: unchanged from before attachments existed. A peer that sends it
    #: explicitly is still understood.
    kind: Literal["audio"] = DEFAULT_KIND
    turn: str
    seq: int = Field(ge=0)
    final: bool = False
    mime: MediaType | None = None
    segment: int | None = Field(default=None, ge=0)
    segment_final: bool = False

    @model_validator(mode="after")
    def _segment_final_needs_a_segment(self) -> AudioHeader:
        if self.segment_final and self.segment is None:
            raise ValueError("segment_final is set but segment is not; say which segment ends.")
        return self


def encode_audio_frame(header: AudioHeader, payload: bytes) -> bytes:
    """Build a binary audio frame.

    Args:
        header: Routing and sequencing for this chunk.
        payload: Raw audio bytes, passed through untouched.

    Returns:
        The framed bytes, ready to send on a WebSocket binary frame.

    Raises:
        ProtocolError: The encoded header exceeds `MAX_HEADER_BYTES`.
    """
    serialised = header.model_dump_json(exclude_none=True, exclude_defaults=True)
    return encode_frame(serialised.encode("utf-8"), payload, what=_WHAT)


def decode_audio_frame(frame: bytes) -> tuple[AudioHeader, bytes]:
    """Split a binary audio frame into its header and payload.

    Args:
        frame: The bytes received on a WebSocket binary frame.

    Returns:
        The validated header and the raw audio payload, which may be empty on
        a final-only frame.

    Raises:
        ProtocolError: The frame was truncated, the declared header length was
            implausible, or the header failed validation. The message says
            which, because a framing bug and a validation bug need different
            fixes.
    """
    raw_header, payload = split_frame(frame, what=_WHAT)
    try:
        header = AudioHeader.model_validate_json(raw_header)
    except ValidationError as error:
        # pydantic reports malformed JSON here too, as `Invalid JSON`.
        raise ProtocolError(
            f"{_WHAT} frame header failed validation: {first_problem(error)}."
        ) from error

    return header, payload


def peek_turn(frame: bytes) -> str:
    """Read only the turn id from a frame, without copying the payload.

    A relay needs this to route a frame it otherwise does not understand.

    Args:
        frame: The bytes received on a WebSocket binary frame.

    Returns:
        The turn id.

    Raises:
        ProtocolError: The frame could not be framed or had no turn id.
    """
    return peek_field(frame, "turn", what=_WHAT)
