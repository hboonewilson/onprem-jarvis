"""Tests for `onprem_jarvis.speech.engine.whisper`."""

from __future__ import annotations

from pathlib import Path

import pytest

from onprem_jarvis.speech.engine.whisper import TRANSCRIBE_SCRIPT, WhisperEngine
from onprem_jarvis.speech.exceptions import InvalidSpeechInputError
from onprem_jarvis.speech.runner import ScriptResult

from ..conftest import FakeRunner

AUDIO = b"OggS-fake-audio"
TIMEOUT_S = 42.0
DIAGNOSTICS = "decode_seconds=0.010\nmodel_load_seconds=0.650\ntranscription_seconds=0.670\n"


@pytest.fixture
def engine(fake_runner: FakeRunner, work_dir: Path) -> WhisperEngine:
    fake_runner.result = ScriptResult(stdout=" Hello there. \n", stderr=DIAGNOSTICS)
    return WhisperEngine(fake_runner, work_dir, timeout_s=TIMEOUT_S)


def test_whisper_transcribe_runs_reference_script_in_plain_mode(
    engine: WhisperEngine, fake_runner: FakeRunner
) -> None:
    engine.transcribe(AUDIO, "audio/ogg")

    ((script, args, timeout_s),) = fake_runner.calls
    assert script == TRANSCRIBE_SCRIPT == "transcribe_opus.py"
    assert args[1:] == ["--plain"]
    assert timeout_s == TIMEOUT_S


def test_whisper_transcribe_hands_the_script_the_uploaded_bytes(
    engine: WhisperEngine, fake_runner: FakeRunner
) -> None:
    engine.transcribe(AUDIO, "audio/ogg")

    audio_path = fake_runner.calls[0][1][0]
    assert fake_runner.files_seen[audio_path] == AUDIO


def test_whisper_transcribe_returns_stripped_stdout(engine: WhisperEngine) -> None:
    assert engine.transcribe(AUDIO, "audio/ogg") == "Hello there."


@pytest.mark.parametrize(
    ("mime", "suffix"),
    [
        ("audio/ogg", ".ogg"),
        ("audio/webm;codecs=opus", ".webm"),
        ("audio/mp4", ".mp4"),
        ("AUDIO/MPEG", ".mp3"),
        ("audio/x-wav", ".wav"),
        ("application/octet-stream", ".audio"),
    ],
)
def test_whisper_transcribe_names_the_temp_file_after_the_reported_mime(
    engine: WhisperEngine, fake_runner: FakeRunner, mime: str, suffix: str
) -> None:
    engine.transcribe(AUDIO, mime)

    assert Path(fake_runner.calls[0][1][0]).suffix == suffix


def test_whisper_transcribe_removes_the_temp_audio_afterwards(
    engine: WhisperEngine, work_dir: Path
) -> None:
    engine.transcribe(AUDIO, "audio/ogg")

    assert list(work_dir.iterdir()) == []


def test_whisper_transcribe_empty_audio_raises_without_running_the_script(
    engine: WhisperEngine, fake_runner: FakeRunner
) -> None:
    with pytest.raises(InvalidSpeechInputError, match="empty"):
        engine.transcribe(b"", "audio/ogg")

    assert fake_runner.calls == []


def test_whisper_transcribe_logs_sizes_and_timings_but_never_the_transcript(
    engine: WhisperEngine, speech_logs: pytest.LogCaptureFixture
) -> None:
    engine.transcribe(AUDIO, "audio/ogg")

    (done,) = [r for r in speech_logs.records if r.getMessage() == "speech.transcription.completed"]
    assert done.__dict__["audio_bytes"] == len(AUDIO)
    assert done.__dict__["transcript_chars"] == len("Hello there.")
    assert done.__dict__["model_load_seconds"] == 0.65
    assert all("Hello there" not in str(r.__dict__) for r in speech_logs.records)
