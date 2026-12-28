"""Playback supply calculations must preserve buffering across uneven segments."""

import pytest

from onprem_jarvis.latency.playback import SegmentTiming, analyze_playback


def test_uneven_segments_expose_gap_and_required_startup_buffer() -> None:
    result = analyze_playback([SegmentTiming(2.0, 2.5), SegmentTiming(6.5, 7.0)], 1.25)
    assert result.gaps_s == (0.0, 2.5)
    assert result.startup_buffer_s == 2.5
    assert result.completed_s == pytest.approx(12.1)


def test_queued_audio_covers_a_later_slow_segment() -> None:
    result = analyze_playback(
        [SegmentTiming(1.0, 10.0), SegmentTiming(2.0, 1.0), SegmentTiming(8.0, 2.0)], 1.0
    )
    assert result.gaps_s == (0.0, 0.0, 0.0)
    assert result.startup_buffer_s == 0
    assert result.completed_s == 14.0


def test_multiple_gaps_need_cumulative_startup_buffer() -> None:
    result = analyze_playback(
        [SegmentTiming(1.0, 1.0), SegmentTiming(4.0, 1.0), SegmentTiming(8.0, 1.0)], 1.0
    )
    assert result.gaps_s == (0.0, 2.0, 3.0)
    assert result.startup_buffer_s == 5.0


def test_empty_audio_has_no_wait_or_completion() -> None:
    result = analyze_playback([], 1.25)
    assert result.gaps_s == ()
    assert result.completed_s == result.startup_buffer_s == 0


@pytest.mark.parametrize("rate", [0, -1, float("nan"), float("inf")])
def test_invalid_playback_rate_is_rejected(rate: float) -> None:
    with pytest.raises(ValueError, match="rate"):
        analyze_playback([], rate)


@pytest.mark.parametrize(
    "samples",
    [
        [SegmentTiming(-1, 1)],
        [SegmentTiming(1, -1)],
        [SegmentTiming(1, float("nan"))],
        [SegmentTiming(2, 1), SegmentTiming(1, 1)],
    ],
)
def test_invalid_or_out_of_order_segments_are_rejected(samples: list[SegmentTiming]) -> None:
    with pytest.raises(ValueError, match="segment"):
        analyze_playback(samples, 1.0)


def test_startup_reserve_covers_late_segments_without_changing_the_audio() -> None:
    samples = [SegmentTiming(1, 1), SegmentTiming(4, 1), SegmentTiming(8, 1)]
    buffered = analyze_playback(samples, 1.0, startup_delay_s=5)
    assert buffered.gaps_s == (0, 0, 0)
    assert buffered.startup_buffer_s == 0
    assert buffered.completed_s == 9


def test_insufficient_startup_reserve_reports_the_remaining_supply_deficit() -> None:
    samples = [SegmentTiming(1, 1), SegmentTiming(4, 1), SegmentTiming(8, 1)]
    buffered = analyze_playback(samples, 1.0, startup_delay_s=2)
    assert buffered.gaps_s == (0, 0, 3)
    assert buffered.startup_buffer_s == 3


@pytest.mark.parametrize("delay", [-1, float("nan"), float("inf")])
def test_invalid_startup_reserve_is_rejected(delay: float) -> None:
    with pytest.raises(ValueError, match="Startup"):
        analyze_playback([], 1.25, startup_delay_s=delay)
