"""Tests for `onprem_jarvis.speech.engine.serialized`."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from unittest.mock import Mock

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from onprem_jarvis.speech.engine.base import Segment
from onprem_jarvis.speech.engine.serialized import SerializedSpeechEngine
from onprem_jarvis.speech.exceptions import GpuBusyError
from onprem_jarvis.speech.gpu_lock import GpuLock


@pytest.fixture
def gpu_lock() -> GpuLock:
    return GpuLock(Path("/srv/voice_models/.gpu.lock"), wait_s=0)


def _engine(
    gpu_lock: GpuLock, transcriber: Mock | None = None, synthesizer: Mock | None = None
) -> SerializedSpeechEngine:
    return SerializedSpeechEngine(transcriber or Mock(), synthesizer or Mock(), gpu_lock)


def test_serialized_transcribe_delegates_to_the_transcriber(gpu_lock: GpuLock) -> None:
    transcriber = Mock(**{"transcribe.return_value": "hi"})

    result = _engine(gpu_lock, transcriber=transcriber).transcribe(b"a", "audio/ogg")

    assert result == "hi"
    transcriber.transcribe.assert_called_once_with(b"a", "audio/ogg")


def test_serialized_synthesize_delegates_to_the_synthesizer(gpu_lock: GpuLock) -> None:
    synthesizer = Mock(**{"synthesize.return_value": iter([b"Og", b"gS"])})

    result = _engine(gpu_lock, synthesizer=synthesizer).synthesize("hi", "Aiden")

    assert b"".join(result) == b"OggS"
    synthesizer.synthesize.assert_called_once_with("hi", "Aiden", None)


def test_serialized_transcribe_while_gpu_held_raises_busy_without_running(
    gpu_lock: GpuLock,
) -> None:
    transcriber = Mock()

    with gpu_lock.hold("other"), pytest.raises(GpuBusyError):
        _engine(gpu_lock, transcriber=transcriber).transcribe(b"a", "audio/ogg")

    transcriber.transcribe.assert_not_called()


def test_serialized_synthesize_while_gpu_held_raises_busy_without_running(
    gpu_lock: GpuLock,
) -> None:
    synthesizer = Mock()

    with gpu_lock.hold("other"), pytest.raises(GpuBusyError):
        _engine(gpu_lock, synthesizer=synthesizer).synthesize("hi", "Aiden")

    synthesizer.synthesize.assert_not_called()


def test_serialized_synthesize_drains_a_lazy_synthesizer_inside_the_lock(
    gpu_lock: GpuLock,
) -> None:
    held_while_producing: list[bool] = []

    def lazy(text: str, voice: str, _cancel: object) -> Iterator[bytes]:
        try:
            with gpu_lock.hold("probe"):
                held_while_producing.append(False)
        except GpuBusyError:
            held_while_producing.append(True)
        yield b"OggS"

    synthesizer = Mock(**{"synthesize.side_effect": lazy})

    _engine(gpu_lock, synthesizer=synthesizer).synthesize("hi", "Aiden")

    assert held_while_producing == [True]


def test_serialized_engine_emits_spans_per_operation(
    gpu_lock: GpuLock, spans: InMemorySpanExporter
) -> None:
    engine = _engine(gpu_lock, synthesizer=Mock(**{"synthesize.return_value": iter([b"OggS"])}))

    engine.transcribe(b"a", "audio/ogg")
    engine.synthesize("hi", "Aiden")

    names = [span.name for span in spans.get_finished_spans()]
    assert names == [
        "speech.engine.serialized.SerializedSpeechEngine.transcribe",
        "speech.engine.serialized.SerializedSpeechEngine.synthesize",
    ]


def test_serialized_synthesize_segments_delivers_the_whole_file_as_one(gpu_lock: GpuLock) -> None:
    synthesizer = Mock(**{"synthesize.return_value": iter([b"Og", b"gS"])})
    segments: list[Segment] = []

    _engine(gpu_lock, synthesizer=synthesizer).synthesize_segments("hi", "Aiden", segments.append)

    assert segments == [Segment(b"OggS", "hi")]
    synthesizer.synthesize.assert_called_once_with("hi", "Aiden", None)


def test_serialized_synthesize_segments_releases_the_gpu_before_delivering(
    gpu_lock: GpuLock,
) -> None:
    synthesizer = Mock(**{"synthesize.return_value": iter([b"OggS"])})
    held: list[bool] = []

    def on_segment(_: Segment) -> None:
        try:
            with gpu_lock.hold("probe"):
                held.append(False)
        except GpuBusyError:
            held.append(True)

    _engine(gpu_lock, synthesizer=synthesizer).synthesize_segments("hi", "Aiden", on_segment)

    assert held == [False]
