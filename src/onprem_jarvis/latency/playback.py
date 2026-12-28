"""Simulate audio consumption from measured segment arrival times and durations."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from onprem_jarvis.latency.exceptions import PlaybackTimingError


@dataclass(frozen=True)
class SegmentTiming:
    """A complete segment's arrival and audio duration, both in seconds."""

    arrival_s: float
    audio_s: float


@dataclass(frozen=True)
class PlaybackResult:
    """Supply gaps, minimal extra startup buffering, and playback completion."""

    gaps_s: tuple[float, ...]
    startup_buffer_s: float
    completed_s: float


def analyze_playback(
    segments: Sequence[SegmentTiming], rate: float, *, startup_delay_s: float = 0.0
) -> PlaybackResult:
    """Consume ordered segments at `rate`, retaining queued audio between arrivals.

    Startup buffer is the minimal extra wait beyond `startup_delay_s` that would
    avoid every supply gap in this measured sequence. It does not predict
    browser decoding, hardware startup or future requests.

    Raises:
        PlaybackTimingError: Rate or timing values are invalid, or arrivals are
            out of order.
    """
    if not math.isfinite(startup_delay_s) or startup_delay_s < 0:
        raise PlaybackTimingError("Startup delay must be finite and nonnegative.")
    if not math.isfinite(rate) or rate <= 0:
        raise PlaybackTimingError("Playback rate must be finite and positive.")
    end = previous = 0.0
    gaps: list[float] = []
    for index, segment in enumerate(segments):
        values = (segment.arrival_s, segment.audio_s)
        if any(not math.isfinite(v) or v < 0 for v in values) or segment.arrival_s < previous:
            raise PlaybackTimingError(
                "Playback segment timings must be finite, nonnegative and ordered."
            )
        gaps.append(max(0.0, segment.arrival_s - end) if index else 0.0)
        arrival = segment.arrival_s + (startup_delay_s if index == 0 else 0.0)
        end = max(end, arrival) + segment.audio_s / rate
        previous = segment.arrival_s
    return PlaybackResult(tuple(gaps), sum(gaps), end)
