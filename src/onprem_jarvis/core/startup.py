"""Timing-only, causal startup experiments; never controls real playback."""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass


def opus_duration(audio: bytes) -> float | None:
    """Inspect complete single-stream Ogg/Opus pages, without decoding audio.

    Unknown, chained, truncated, or non-Opus input disables the experiment.
    This is duration inspection, not a checksum or codec validator.
    """
    offset = 0
    preskip = None
    serial = None
    final = None
    while offset < len(audio):
        if audio[offset : offset + 4] != b"OggS" or offset + 27 > len(audio):
            return None
        if audio[offset + 4] != 0:
            return None
        count = audio[offset + 26]
        table_end = offset + 27 + count
        end = table_end + sum(audio[offset + 27 : table_end])
        if table_end > len(audio) or end > len(audio):
            return None
        stream = audio[offset + 14 : offset + 18]
        if serial is not None and serial != stream:
            return None
        serial = stream
        payload = audio[table_end:end]
        if preskip is None:
            if not payload.startswith(b"OpusHead") or len(payload) < 12:
                return None
            preskip = int(struct.unpack_from("<H", payload, 10)[0])
        if audio[offset + 5] & 4:
            final = int(struct.unpack_from("<Q", audio, offset + 6)[0])
            if end != len(audio):
                return None
        offset = end
    if final is None or preskip is None or final < preskip or final == 2**64 - 1:
        return None
    return (final - preskip) / 48000


@dataclass
class StartupShadow:
    """Start only on received segments; optionally require two observed intervals.

    Prediction uses the largest observed interval times 1.5 plus one second.
    This heuristic cannot guarantee future supply. Unknown duration fails closed.
    All audio reserves are measured at the actual 1.25x playback rate.
    """

    reserve_s: float = 6.0
    predict: bool = False
    started_s: float | None = None
    gap_s: float = 0.0
    _queued: float = 0.0
    _end: float = 0.0
    _previous: float = 0.0
    _max_interval: float = 0.0
    _count: int = 0
    _unknown: bool = False

    def receive(self, arrival_s: float, duration_s: float | None) -> None:
        """Observe one complete segment, without inspecting future arrivals."""
        if self._count:
            self._max_interval = max(self._max_interval, arrival_s - self._previous)
        self._previous = arrival_s
        self._count += 1
        if duration_s is None or not math.isfinite(duration_s) or duration_s <= 0:
            self._unknown = True
            return
        playable = duration_s / 1.25
        self._queued += playable
        if self.started_s is not None:
            self.gap_s += max(0.0, arrival_s - self._end)
            self._end = max(arrival_s, self._end) + playable
            return
        required = (
            max(self.reserve_s, self._max_interval * 1.5 + 1) if self.predict else self.reserve_s
        )
        confident = not self.predict or self._count >= 3
        if not self._unknown and confident and self._queued >= required:
            self.started_s = arrival_s
            self._end = arrival_s + self._queued

    def finish(self, complete_s: float) -> dict[str, int]:
        """Report hypothetical savings and supply gaps against whole-reply start."""
        start = self.started_s if self.started_s is not None else complete_s
        return {
            "saved_ms": round(max(0, complete_s - start) * 1000),
            "gap_ms": round(self.gap_s * 1000),
            "segments": self._count,
            "unknown_duration": int(self._unknown),
        }
