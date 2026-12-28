"""The `/segments` stream: length-prefixed records, one per synthesis unit.

Each record is a 4-byte big-endian text length, the unit's UTF-8 text, a
4-byte audio length and a complete Ogg/Opus file. A zero text length ends the
stream (`docs/design/design-speech-http-api.md`).
"""

from __future__ import annotations

import struct
from collections.abc import AsyncIterator
from typing import Final

from onprem_jarvis.bridge.exceptions import SynthesisError
from onprem_jarvis.bridge.turn_ports import SpeechSegment

_RECORD_LENGTH: Final = struct.Struct(">I")


async def read_records(chunks: AsyncIterator[bytes], text: str) -> AsyncIterator[SpeechSegment]:
    """Split the segment stream into its records, insisting on the end record.

    Args:
        chunks: The response body as it arrives.
        text: The reply being spoken, for the error message.

    Raises:
        SynthesisError: The stream stopped before its end record.
    """
    buffer = bytearray()
    count = 0
    async for chunk in chunks:
        buffer += chunk
        while len(buffer) >= _RECORD_LENGTH.size:
            if _RECORD_LENGTH.unpack_from(buffer)[0] == 0:
                return
            segment = _take_record(buffer)
            if segment is None:
                break
            yield segment
            count += 1
    raise SynthesisError(
        f"The speech service's stream stopped part-way, after {count} segment(s) of "
        f"{len(text)} chars. See speech.segments.failed in the speech service logs."
    )


def _take_record(buffer: bytearray) -> SpeechSegment | None:
    """Remove and return the first whole record (text, then audio), if one is buffered."""
    size = _RECORD_LENGTH.size
    (text_length,) = _RECORD_LENGTH.unpack_from(buffer)
    audio_at = size + text_length
    if len(buffer) < audio_at + size:
        return None
    (audio_length,) = _RECORD_LENGTH.unpack_from(buffer, audio_at)
    end = audio_at + size + audio_length
    if len(buffer) < end:
        return None
    text = buffer[size:audio_at].decode("utf-8", errors="replace")
    segment = SpeechSegment(text=text, audio=bytes(buffer[audio_at + size : end]))
    del buffer[:end]
    return segment
