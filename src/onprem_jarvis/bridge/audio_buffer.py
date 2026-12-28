"""Reassembles one voice turn's recording from `audio.chunk` frames.

Chunks are ordered by `seq`, never by arrival, and the recording is complete
only once the final chunk and every seq before it have arrived.
"""

from __future__ import annotations

from typing import Final

from onprem_jarvis.core.exceptions import ProtocolError
from onprem_jarvis.protocol import AudioHeader

#: A tap-to-talk utterance is seconds long; ~25 MiB is many minutes of Opus.
MAX_RECORDING_BYTES: Final = 25 * 1024 * 1024
UNKNOWN_MIME: Final = "application/octet-stream"


class AudioTooLargeError(ProtocolError):
    """The recording exceeded the size cap."""


class AudioBuffer:
    """Collects one turn's audio chunks.

    Args:
        turn: The turn whose chunks this buffer accepts.
        max_bytes: Size cap for the whole recording.
    """

    def __init__(self, turn: str, *, max_bytes: int = MAX_RECORDING_BYTES) -> None:
        self.turn = turn
        self._max_bytes = max_bytes
        self._chunks: dict[int, bytes] = {}
        self._size = 0
        self._final_seq: int | None = None
        self._mime: str | None = None

    @property
    def complete(self) -> bool:
        """True once the final chunk and every earlier seq have arrived."""
        return self._final_seq is not None and len(self._chunks) == self._final_seq + 1

    @property
    def mime(self) -> str:
        """The MIME type the browser reported, as given."""
        return self._mime or UNKNOWN_MIME

    def add(self, header: AudioHeader, payload: bytes) -> None:
        """Accept one chunk. A repeated seq keeps the first copy.

        Raises:
            ProtocolError: The chunk is for another turn or follows the final seq.
            AudioTooLargeError: The recording would exceed the size cap.
        """
        if header.turn != self.turn:
            raise ProtocolError(f"Audio chunk for turn {header.turn} arrived during {self.turn}.")
        if self._final_seq is not None and header.seq > self._final_seq:
            raise ProtocolError(
                f"Audio chunk seq {header.seq} arrived after the final seq {self._final_seq}."
            )
        if header.seq in self._chunks:
            return
        if self._size + len(payload) > self._max_bytes:
            raise AudioTooLargeError(
                f"Recording for turn {self.turn} exceeds {self._max_bytes} bytes. "
                f"Record a shorter message."
            )
        self._chunks[header.seq] = payload
        self._size += len(payload)
        self._mime = self._mime or header.mime
        if header.final:
            self._final_seq = header.seq

    def audio(self) -> bytes:
        """The whole recording, in seq order.

        Raises:
            ProtocolError: Called before the recording is complete.
        """
        if not self.complete:
            raise ProtocolError(f"Recording for turn {self.turn} is incomplete.")
        return b"".join(self._chunks[seq] for seq in sorted(self._chunks))
