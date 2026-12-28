"""`TurnTimeline`: one log line per turn, with every boundary as an offset."""

from __future__ import annotations

import logging

import pytest

from onprem_jarvis.bridge.timeline import TurnTimeline


class FakeClock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def timeline_records(logs: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in logs.records if r.getMessage() == "bridge.turn.timeline"]


def test_emit_logs_marks_as_millisecond_offsets_from_the_start(
    logs: pytest.LogCaptureFixture,
) -> None:
    clock = FakeClock()
    timeline = TurnTimeline("t-1", "voice", clock=clock, wall=lambda: 1_700_000_000.5)
    clock.now = 100.25
    timeline.mark("audio_received")
    clock.now = 101.0
    timeline.mark("transcribed")

    timeline.emit("ok")

    [record] = timeline_records(logs)
    assert record.turn == "t-1"
    assert record.mode == "voice"
    assert record.outcome == "ok"
    assert record.started_at == 1_700_000_000.5
    assert record.audio_received_ms == 250
    assert record.transcribed_ms == 1000
    assert record.total_ms == 1000


def test_first_mark_of_a_name_wins() -> None:
    clock = FakeClock()
    timeline = TurnTimeline("t-1", "text", clock=clock)
    clock.now = 100.1
    timeline.mark("first_delta")
    clock.now = 100.9
    timeline.mark("first_delta")

    assert timeline.marks == {"first_delta": 100}


def test_emit_happens_once(logs: pytest.LogCaptureFixture) -> None:
    timeline = TurnTimeline("t-1", "text", clock=FakeClock())

    timeline.emit("ok")
    timeline.emit("cancelled")

    assert [r.outcome for r in timeline_records(logs)] == ["ok"]


def test_marks_after_emit_are_ignored(logs: pytest.LogCaptureFixture) -> None:
    timeline = TurnTimeline("t-1", "text", clock=FakeClock())
    timeline.emit("cancelled")

    timeline.mark("audio_sent")

    assert timeline.marks == {}
