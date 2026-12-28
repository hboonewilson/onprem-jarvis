"""Tests for `onprem_jarvis.speech.runner`."""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from onprem_jarvis.speech.exceptions import EngineFailedError, EngineTimeoutError
from onprem_jarvis.speech.runner import ScriptResult, SubprocessScriptRunner, parse_diagnostics

VOICE_MODELS = Path("/srv/voice_models")
PYTHON = VOICE_MODELS / ".venv/bin/python"


def _completed(returncode: int = 0, stdout: str = "", stderr: str = "") -> Mock:
    return Mock(return_value=subprocess.CompletedProcess([], returncode, stdout, stderr))


def _runner(run_process: Mock) -> SubprocessScriptRunner:
    return SubprocessScriptRunner(VOICE_MODELS, PYTHON, run_process=run_process)


def test_runner_runs_script_with_voice_models_python_from_that_directory() -> None:
    run_process = _completed(stdout="hello\n")

    _runner(run_process).run("transcribe_opus.py", ["in.ogg", "--plain"], timeout_s=5)

    call: Any = run_process.call_args
    assert call.args[0] == [
        str(PYTHON),
        str(VOICE_MODELS / "transcribe_opus.py"),
        "in.ogg",
        "--plain",
    ]
    assert call.kwargs["cwd"] == VOICE_MODELS
    assert call.kwargs["timeout"] == 5
    assert call.kwargs["capture_output"] is True


def test_runner_success_returns_stdout_and_stderr_separately() -> None:
    result = _runner(_completed(stdout="out", stderr="err")).run("x.py", [], timeout_s=5)

    assert result == ScriptResult(stdout="out", stderr="err")


def test_runner_non_zero_exit_raises_engine_failed_naming_the_script_and_status() -> None:
    run_process = _completed(returncode=2, stderr="banner\nerror: CUDA is unavailable\n")

    with pytest.raises(EngineFailedError, match=r"speech\.script\.failed") as caught:
        _runner(run_process).run("tts.py", [], timeout_s=5)

    assert "tts.py" in str(caught.value)
    assert "2" in str(caught.value)


def test_runner_non_zero_exit_keeps_stderr_out_of_the_error_message() -> None:
    """The message reaches the caller in a 502 body; stderr carries local paths."""
    stderr = f"Traceback\nFileNotFoundError: {Path.home()}/voice_models/tmp/x9f2.wav\n"
    run_process = _completed(returncode=1, stderr=stderr)

    with pytest.raises(EngineFailedError) as caught:
        _runner(run_process).run("tts.py", [], timeout_s=5)

    message = str(caught.value)
    assert "FileNotFoundError" not in message
    assert str(Path.home()) not in message
    assert "/" not in message.replace("speech.script.failed", "")


def test_runner_non_zero_exit_logs_error_with_stderr_tail_not_stdout(
    speech_logs: pytest.LogCaptureFixture,
) -> None:
    run_process = _completed(returncode=1, stdout="secret transcript", stderr="Traceback")

    with pytest.raises(EngineFailedError):
        _runner(run_process).run("x.py", [], timeout_s=5)

    failed = [r for r in speech_logs.records if r.getMessage() == "speech.script.failed"]
    assert failed[0].levelno == logging.ERROR
    assert failed[0].__dict__["stderr_tail"] == "Traceback"
    assert "secret transcript" not in speech_logs.text
    assert all("secret transcript" not in str(r.__dict__) for r in speech_logs.records)


def test_runner_timeout_raises_engine_timeout_naming_the_budget() -> None:
    run_process = Mock(side_effect=subprocess.TimeoutExpired(cmd="x", timeout=5))

    with pytest.raises(EngineTimeoutError, match="5"):
        _runner(run_process).run("x.py", [], timeout_s=5)


def test_runner_missing_interpreter_raises_engine_failed_with_setup_hint() -> None:
    run_process = Mock(side_effect=FileNotFoundError(str(PYTHON)))

    with pytest.raises(EngineFailedError, match="SPEECH_VOICE_MODELS_DIR"):
        _runner(run_process).run("x.py", [], timeout_s=5)


def test_runner_missing_interpreter_keeps_the_path_in_the_log_only(
    speech_logs: pytest.LogCaptureFixture,
) -> None:
    """Same leak as a failed script: the message is echoed in the 502 body."""
    run_process = Mock(side_effect=FileNotFoundError(str(PYTHON)))

    with pytest.raises(EngineFailedError) as caught:
        _runner(run_process).run("x.py", [], timeout_s=5)

    assert str(PYTHON) not in str(caught.value)
    unstartable = [r for r in speech_logs.records if r.getMessage() == "speech.script.unstartable"]
    assert unstartable[0].__dict__["python"] == str(PYTHON)


def test_runner_run_emits_a_span_tagged_with_the_script(spans: InMemorySpanExporter) -> None:
    _runner(_completed()).run("transcribe_opus.py", [], timeout_s=5)

    (span,) = spans.get_finished_spans()
    assert span.name == "speech.runner.SubprocessScriptRunner.run"
    assert span.attributes is not None
    assert span.attributes["speech.script"] == "transcribe_opus.py"


def test_parse_diagnostics_keeps_numeric_key_value_lines_only() -> None:
    output = "chunks=1\nmodel_load_seconds=1.50\nopus=/tmp/x.ogg\nSoX banner\nbad=1.2.3\n"

    assert parse_diagnostics(output) == {"chunks": 1.0, "model_load_seconds": 1.5}
