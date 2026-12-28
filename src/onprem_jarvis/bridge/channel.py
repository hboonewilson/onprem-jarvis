"""The browser-bound channel. Every frame leaving for the browser goes here.

That makes it the one place the redaction gate is enforced: each string of
each control payload, nested ones included, is redacted before serialization,
so no caller can forget to.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Final, Protocol

from pydantic import BaseModel

from onprem_jarvis.bridge.redaction import Redactor
from onprem_jarvis.protocol import AudioHeader, Message, encode_audio_frame, serialize

#: Small enough to keep the socket responsive, large enough to be few frames.
TTS_CHUNK_BYTES: Final = 32 * 1024


class FrameSink(Protocol):
    """Somewhere frames can be written, e.g. one browser WebSocket."""

    async def send(self, frame: str | bytes) -> None:
        """Write one text or binary frame."""


def redact_message(message: Message, redactor: Redactor) -> Message:
    """`message` with every string of its payload redacted, nested ones included."""
    return message.model_copy(update={"payload": _redact(message.payload, redactor)})


def _redact(value: Any, redactor: Redactor) -> Any:
    if isinstance(value, str) and not isinstance(value, Enum):
        return redactor.redact(value)
    if isinstance(value, BaseModel):
        return value.model_copy(update={name: _redact(item, redactor) for name, item in value})
    if isinstance(value, list):
        return [_redact(item, redactor) for item in value]
    return value


class BrowserChannel:
    """Sends protocol messages and TTS audio to one browser.

    Args:
        sink: The connection to write to.
        redactor: The gate applied to every outbound string.
        audio_chunk_bytes: Payload size of each `tts.chunk` frame.
    """

    def __init__(
        self, sink: FrameSink, redactor: Redactor, *, audio_chunk_bytes: int = TTS_CHUNK_BYTES
    ) -> None:
        self._sink = sink
        self._redactor = redactor
        self._chunk_bytes = audio_chunk_bytes

    async def send(self, message: Message) -> None:
        """Redact and send one control message, nested strings included."""
        await self._sink.send(serialize(redact_message(message, self._redactor)))

    async def send_unredacted(self, message: Message) -> None:
        """Send one control message as it is: only for Files-tab trees.

        File names come from the roots the user approved, never from the
        agent; redacting one would break the browser's tree hash
        (`onprem_jarvis.bridge.file_sync`).
        """
        await self._sink.send(serialize(message))

    def reply_audio(self, turn: str) -> ReplyAudio:
        """A sender for `turn`'s spoken reply, segment by segment."""
        return ReplyAudio(self._sink, turn, chunk_bytes=self._chunk_bytes)


class ReplyAudio:
    """Sends one turn's spoken reply to the browser, a segment at a time.

    Each segment is a complete Ogg/Opus file sent as `tts.chunk` frames: seq
    runs on across segments, every chunk names its segment, and the last chunk
    of each has `segment_final`. `end` sends one `final` frame with no
    segment and no audio: nothing more is coming.

    Args:
        sink: The browser connection.
        turn: The turn the reply belongs to.
        chunk_bytes: Payload size of each frame.
    """

    def __init__(self, sink: FrameSink, turn: str, *, chunk_bytes: int) -> None:
        self._sink = sink
        self._turn = turn
        self._chunk_bytes = chunk_bytes
        self._seq = 0
        self.segments = 0

    async def send_segment(self, audio: bytes) -> int:
        """Send one segment; returns the frames it took.

        Raises:
            ValueError: `audio` is empty; a segment is always a whole file.
        """
        if not audio:
            raise ValueError("A reply segment cannot be empty; it is always a whole Ogg file.")
        size = self._chunk_bytes
        chunks = [audio[i : i + size] for i in range(0, len(audio), size)]
        for index, chunk in enumerate(chunks):
            last = index == len(chunks) - 1
            header = AudioHeader(
                turn=self._turn, seq=self._seq, segment=self.segments, segment_final=last
            )
            await self._sink.send(encode_audio_frame(header, chunk))
            self._seq += 1
        self.segments += 1
        return len(chunks)

    async def end(self) -> None:
        """Tell the browser the reply has no more segments."""
        header = AudioHeader(turn=self._turn, seq=self._seq, final=True)
        await self._sink.send(encode_audio_frame(header, b""))
        self._seq += 1
