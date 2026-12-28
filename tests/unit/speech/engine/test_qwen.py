"""Tests for `onprem_jarvis.speech.engine.qwen`."""

from __future__ import annotations

from pathlib import Path

import pytest

from onprem_jarvis.speech.engine.qwen import RENDER_SCRIPT, QwenEngine
from onprem_jarvis.speech.engine.staging import SPEAKING_INSTRUCTION
from onprem_jarvis.speech.exceptions import EngineFailedError, InvalidSpeechInputError
from onprem_jarvis.speech.runner import ScriptResult

from ..conftest import FakeRunner

TEXT = "The build passed. Two tests were slow."
OGG = b"OggS-fake-opus"
TIMEOUT_S = 99.0
RENDER_STDOUT = (
    "chunks=1\nmodel_load_seconds=1.500\nchunk=1/1 status=rendered\n"
    "audio_duration_seconds=2.960\ntotal_seconds=5.800\noutput=/tmp/x/reply.ogg\n"
)


@pytest.fixture
def engine(fake_runner: FakeRunner, work_dir: Path) -> QwenEngine:
    fake_runner.output_bytes = OGG
    fake_runner.result = ScriptResult(stdout=RENDER_STDOUT, stderr="SoX could not be found!")
    return QwenEngine(fake_runner, work_dir, timeout_s=TIMEOUT_S)


def _args(fake_runner: FakeRunner) -> list[str]:
    return fake_runner.calls[0][1]


def test_qwen_synthesize_runs_the_reference_longform_renderer(
    engine: QwenEngine, fake_runner: FakeRunner
) -> None:
    engine.synthesize(TEXT, "Ryan")

    ((script, _, timeout_s),) = fake_runner.calls
    assert script == RENDER_SCRIPT == "render_longform_opus.py"
    assert timeout_s == TIMEOUT_S


def test_qwen_synthesize_passes_text_through_a_file_not_argv(
    engine: QwenEngine, fake_runner: FakeRunner
) -> None:
    engine.synthesize(TEXT, "Ryan")

    args = _args(fake_runner)
    assert all(TEXT not in arg for arg in args)
    assert fake_runner.files_seen[args[0]] == TEXT.encode("utf-8")


def test_qwen_synthesize_passes_speaker_and_conversational_instruction(
    engine: QwenEngine, fake_runner: FakeRunner
) -> None:
    engine.synthesize(TEXT, "Ryan")

    args = _args(fake_runner)
    assert args[args.index("--speaker") + 1] == "Ryan"
    assert args[args.index("--instruct") + 1] == SPEAKING_INSTRUCTION
    assert SPEAKING_INSTRUCTION == "Speak clearly in a calm, friendly tone."


@pytest.mark.parametrize("flag", ["--max-new-tokens", "--max-chars", "--pause-seconds"])
def test_qwen_synthesize_never_overrides_the_renderer_unit_constants(
    engine: QwenEngine, fake_runner: FakeRunner, flag: str
) -> None:
    engine.synthesize(TEXT, "Ryan")

    assert flag not in _args(fake_runner)


def test_qwen_synthesize_returns_the_rendered_ogg_bytes(engine: QwenEngine) -> None:
    assert b"".join(engine.synthesize(TEXT, "Ryan")) == OGG


def test_qwen_synthesize_removes_its_temp_files_afterwards(
    engine: QwenEngine, work_dir: Path
) -> None:
    engine.synthesize(TEXT, "Ryan")

    assert list(work_dir.iterdir()) == []


def test_qwen_synthesize_without_output_file_raises_engine_failed(
    engine: QwenEngine, fake_runner: FakeRunner
) -> None:
    fake_runner.output_bytes = None

    with pytest.raises(EngineFailedError, match=RENDER_SCRIPT):
        engine.synthesize(TEXT, "Ryan")


def test_qwen_synthesize_with_empty_output_file_raises_engine_failed(
    engine: QwenEngine, fake_runner: FakeRunner
) -> None:
    fake_runner.output_bytes = b""

    with pytest.raises(EngineFailedError, match="empty"):
        engine.synthesize(TEXT, "Ryan")


def test_qwen_synthesize_blank_text_raises_without_running_the_script(
    engine: QwenEngine, fake_runner: FakeRunner
) -> None:
    with pytest.raises(InvalidSpeechInputError, match="empty"):
        engine.synthesize("  \n", "Ryan")

    assert fake_runner.calls == []


def test_qwen_synthesize_logs_sizes_and_timings_but_never_the_text(
    engine: QwenEngine, speech_logs: pytest.LogCaptureFixture
) -> None:
    engine.synthesize(TEXT, "Ryan")

    (done,) = [r for r in speech_logs.records if r.getMessage() == "speech.synthesis.completed"]
    assert done.__dict__["text_chars"] == len(TEXT)
    assert done.__dict__["audio_bytes"] == len(OGG)
    assert done.__dict__["voice"] == "Ryan"
    assert done.__dict__["audio_duration_seconds"] == 2.96
    assert all("build passed" not in str(r.__dict__) for r in speech_logs.records)
