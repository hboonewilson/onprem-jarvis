"""ResidentEngine.synthesize_segments: each unit's file as soon as the worker writes it."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from onprem_jarvis.speech.engine.base import Segment
from onprem_jarvis.speech.exceptions import (
    EngineFailedError,
    InvalidSpeechInputError,
    SpeechCancelledError,
)

from .fake_worker import FakeModels, Launcher, engine_for


@pytest.fixture
def models() -> FakeModels:
    return FakeModels()


def test_segments_arrive_in_order(models: FakeModels, tmp_path: Path) -> None:
    engine = engine_for(Launcher(models), tmp_path)
    segments: list[Segment] = []

    engine.synthesize_segments("One. Two. Three.", "Aiden", segments.append)

    assert segments == [Segment(f"OggS:Aiden:{i}".encode(), f"Unit {i}.") for i in range(3)]
    assert models.texts == ["One. Two. Three."]


def test_a_segment_is_delivered_while_later_units_still_render(
    models: FakeModels, tmp_path: Path
) -> None:
    engine = engine_for(Launcher(models), tmp_path)
    models.hold_after_first_segment = True
    rendering_when_delivered: list[bool] = []

    def on_segment(_: Segment) -> None:
        rendering_when_delivered.append(models.texts == [])
        models.hold.clear()

    engine.synthesize_segments("One. Two.", "Aiden", on_segment)

    assert rendering_when_delivered[0] is True
    assert len(rendering_when_delivered) == 3


def test_cancel_after_a_segment_stops_the_rest(models: FakeModels, tmp_path: Path) -> None:
    launcher = Launcher(models)
    engine = engine_for(launcher, tmp_path)
    models.hold_after_first_segment = True
    cancel = threading.Event()
    segments: list[bytes] = []

    def on_segment(segment: Segment) -> None:
        segments.append(segment.audio)
        cancel.set()

    with pytest.raises(SpeechCancelledError):
        engine.synthesize_segments("One. Two. Three.", "Aiden", on_segment, cancel)

    assert segments == [b"OggS:Aiden:0"]
    models.hold.clear()
    assert len(launcher.workers) == 1


def test_a_missing_segment_file_is_a_failure(models: FakeModels, tmp_path: Path) -> None:
    models.write_output = False
    engine = engine_for(Launcher(models), tmp_path)

    with pytest.raises(EngineFailedError, match="segment 0"):
        engine.synthesize_segments("Hi.", "Aiden", lambda _: None)


def test_blank_text_is_refused_before_the_worker(models: FakeModels, tmp_path: Path) -> None:
    launcher = Launcher(models)

    with pytest.raises(InvalidSpeechInputError):
        engine_for(launcher, tmp_path).synthesize_segments("  ", "Aiden", lambda _: None)

    assert launcher.workers == []


def test_segment_files_are_removed(models: FakeModels, tmp_path: Path) -> None:
    engine = engine_for(Launcher(models), tmp_path)

    engine.synthesize_segments("One.", "Aiden", lambda _: None)

    assert list(tmp_path.iterdir()) == []


def test_each_segment_and_the_completion_are_logged_without_text(
    models: FakeModels, tmp_path: Path, speech_logs: pytest.LogCaptureFixture
) -> None:
    engine = engine_for(Launcher(models), tmp_path)

    engine.synthesize_segments("my secret plans", "Aiden", lambda _: None)

    segments = [r.__dict__ for r in speech_logs.records if r.getMessage() == "speech.segment.sent"]
    assert [s["segment"] for s in segments] == [0, 1, 2]
    assert segments[0]["render_seconds"] == 0.5
    assert segments[0]["audio_bytes"] == len(b"OggS:Aiden:0")
    [done] = [
        r.__dict__ for r in speech_logs.records if r.getMessage() == "speech.synthesis.completed"
    ]
    assert done["segments"] == 3
    assert "secret" not in speech_logs.text
