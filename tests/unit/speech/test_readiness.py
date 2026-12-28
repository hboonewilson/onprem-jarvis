"""Tests for `onprem_jarvis.speech.readiness`."""

from __future__ import annotations

from pathlib import Path

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from onprem_jarvis.speech.config import SpeechConfig
from onprem_jarvis.speech.readiness import GPU_DEVICE, ReadinessProbe, readiness_checks


def test_readiness_checks_cover_interpreter_scripts_models_gpu_and_work_dir(
    config: SpeechConfig,
) -> None:
    checks = readiness_checks(config)

    root = config.voice_models_dir
    assert checks == {
        "interpreter": root / ".venv/bin/python",
        "transcribe_script": root / "transcribe_opus.py",
        "tts_script": root / "tts_to_opus.py",
        "render_script": root / "render_longform_opus.py",
        "whisper_model": root / "models/whisper-large-v3-turbo",
        "qwen_model": root / "models/Qwen3-TTS-12Hz-0.6B-CustomVoice",
        "gpu_device": GPU_DEVICE,
        "work_dir": config.work_dir,
    }
    assert Path("/dev/nvidia0") == GPU_DEVICE


def test_readiness_probe_with_every_path_present_is_ready(tmp_path: Path) -> None:
    (tmp_path / "a").touch()
    (tmp_path / "b").mkdir()

    report = ReadinessProbe({"a": tmp_path / "a", "b": tmp_path / "b"}).check()

    assert report.ready is True
    assert report.checks == {"a": True, "b": True}


def test_readiness_probe_with_a_missing_path_is_not_ready_and_says_which(tmp_path: Path) -> None:
    (tmp_path / "a").touch()

    report = ReadinessProbe({"a": tmp_path / "a", "model": tmp_path / "missing"}).check()

    assert report.ready is False
    assert report.checks == {"a": True, "model": False}


def test_readiness_probe_logs_only_when_readiness_changes(
    tmp_path: Path, speech_logs: pytest.LogCaptureFixture
) -> None:
    probe = ReadinessProbe({"model": tmp_path / "model"})

    probe.check()
    probe.check()
    (tmp_path / "model").mkdir()
    probe.check()

    changes = [r for r in speech_logs.records if r.getMessage() == "speech.readiness.changed"]
    assert [r.__dict__["ready"] for r in changes] == [False, True]
    assert changes[0].__dict__["missing"] == ["model"]


def test_readiness_probe_check_emits_a_span(tmp_path: Path, spans: InMemorySpanExporter) -> None:
    ReadinessProbe({}).check()

    assert [s.name for s in spans.get_finished_spans()] == ["speech.readiness.ReadinessProbe.check"]


def test_readiness_probe_runs_callable_checks(tmp_path: Path) -> None:
    (tmp_path / "a").touch()

    report = ReadinessProbe({"a": tmp_path / "a", "worker": lambda: False}).check()

    assert report.ready is False
    assert report.checks == {"a": True, "worker": False}
