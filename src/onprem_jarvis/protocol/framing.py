"""How a binary frame is put together, shared by audio and attachments.

Neither audio nor a file travels as JSON. Base64 would inflate every chunk by
a third for no benefit, and a future relay must be able to forward bytes
without parsing them. So each binary frame is a length-prefixed JSON header
followed by the raw bytes:

```text
| uint32 big-endian header length | UTF-8 JSON header | payload |
```

The header carries only routing and sequencing — never the bytes themselves,
and never a file's name or type — so a relay can read the header, forward the
frame, and remain ignorant of what is in it.

A header's `kind` says which header it is (`peek_kind`). It is absent on an
audio frame, because audio was the only binary frame before attachments
existed and an older peer must still see what it always saw.
"""

from __future__ import annotations

import json
import struct
from typing import Final

from onprem_jarvis.core.exceptions import ProtocolError

_LENGTH_PREFIX: Final = ">I"
_LENGTH_PREFIX_BYTES: Final = 4

#: A header larger than this is treated as a framing error rather than trusted,
#: so a corrupt prefix cannot make us allocate wildly.
MAX_HEADER_BYTES: Final = 4096

#: What a binary frame carries when its header does not say.
DEFAULT_KIND: Final = "audio"


def encode_frame(
    header_bytes: bytes, payload: bytes, *, what: str, max_header_bytes: int = MAX_HEADER_BYTES
) -> bytes:
    """Build a binary frame from a serialised header and a payload.

    Each kind of frame serialises its own header, because what may be left
    out differs: an audio header omits its defaults, so an older peer sees the
    bytes it always saw, while an attachment header must state the `kind`
    that tells the two apart.

    Args:
        header_bytes: The header, already JSON and UTF-8.
        payload: Raw bytes, passed through untouched.
        what: The frame's name, for error messages ("Audio", "Attachment").
        max_header_bytes: The header limit; the default is the protocol's.

    Returns:
        The framed bytes, ready to send on a WebSocket binary frame.

    Raises:
        ProtocolError: The header exceeds `max_header_bytes`.
    """
    if len(header_bytes) > max_header_bytes:
        raise ProtocolError(
            f"{what} frame header is {len(header_bytes)} bytes, over the "
            f"{max_header_bytes} limit. Headers carry routing only; move "
            f"anything larger into a control message."
        )
    return struct.pack(_LENGTH_PREFIX, len(header_bytes)) + header_bytes + payload


def split_frame(frame: bytes, *, what: str) -> tuple[bytes, bytes]:
    """Split a binary frame into its raw JSON header and its payload.

    Args:
        frame: The bytes received on a WebSocket binary frame.
        what: The frame's name, for error messages.

    Returns:
        The header's bytes, unparsed, and the payload, which may be empty.

    Raises:
        ProtocolError: Too short for a prefix, an implausible declared length,
            or fewer bytes than declared. The message says which, because a
            framing bug and a validation bug need different fixes.
    """
    if len(frame) < _LENGTH_PREFIX_BYTES:
        raise ProtocolError(
            f"{what} frame is {len(frame)} bytes, too short to hold a "
            f"{_LENGTH_PREFIX_BYTES}-byte header length prefix."
        )
    header_length = int(struct.unpack(_LENGTH_PREFIX, frame[:_LENGTH_PREFIX_BYTES])[0])
    if header_length > MAX_HEADER_BYTES:
        raise ProtocolError(
            f"{what} frame declares a {header_length}-byte header, over the "
            f"{MAX_HEADER_BYTES} limit. The length prefix is probably corrupt."
        )
    header_end = _LENGTH_PREFIX_BYTES + header_length
    if len(frame) < header_end:
        raise ProtocolError(
            f"{what} frame declares a {header_length}-byte header but only "
            f"{len(frame) - _LENGTH_PREFIX_BYTES} bytes follow the prefix. "
            f"The frame was truncated in transit."
        )
    return frame[_LENGTH_PREFIX_BYTES:header_end], frame[header_end:]


def peek_field(frame: bytes, field: str, *, what: str, default: str | None = None) -> str:
    """Read one string field from a frame's header, without copying the payload.

    A receiver needs this to choose a decoder, and a relay to route a frame it
    otherwise does not understand.

    Args:
        frame: The bytes received on a WebSocket binary frame.
        field: The header field to read.
        what: The frame's name, for error messages.
        default: What an absent field means; `None` to make absence an error.

    Returns:
        The field's value.

    Raises:
        ProtocolError: The frame could not be framed, its header was not a
            JSON object, or the field was absent with no default.
    """
    raw_header, _ = split_frame(frame, what=what)
    try:
        raw = json.loads(raw_header)
    except ValueError as error:
        raise ProtocolError(f"{what} frame header was not valid JSON: {error}") from error
    value = raw.get(field, default) if isinstance(raw, dict) else None
    if not isinstance(value, str) or not value:
        raise ProtocolError(f"{what} frame header has no usable '{field}' field.")
    return value
