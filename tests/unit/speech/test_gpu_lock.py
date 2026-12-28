"""Tests for `onprem_jarvis.speech.gpu_lock`."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from onprem_jarvis.speech.exceptions import GpuBusyError
from onprem_jarvis.speech.gpu_lock import GpuLock

LOCK_PATH = Path("/srv/voice_models/.gpu.lock")


@pytest.fixture
def gpu_lock() -> GpuLock:
    """A lock that gives up immediately, so tests never wait."""
    return GpuLock(LOCK_PATH, wait_s=0)


def test_gpu_lock_second_holder_while_held_raises_gpu_busy(gpu_lock: GpuLock) -> None:
    with gpu_lock.hold("transcribe"), pytest.raises(GpuBusyError, match="synthesize"):  # noqa: SIM117
        with gpu_lock.hold("synthesize"):
            pass


def test_gpu_lock_busy_error_names_the_wait_budget_and_lock_file(gpu_lock: GpuLock) -> None:
    with gpu_lock.hold("transcribe"), pytest.raises(GpuBusyError) as caught:  # noqa: SIM117
        with gpu_lock.hold("synthesize"):
            pass

    assert "0" in str(caught.value)
    assert str(LOCK_PATH) in str(caught.value)


def test_gpu_lock_is_released_after_the_holder_finishes(gpu_lock: GpuLock) -> None:
    with gpu_lock.hold("transcribe"):
        pass

    with gpu_lock.hold("synthesize"):
        pass


def test_gpu_lock_is_released_when_the_holder_raises(gpu_lock: GpuLock) -> None:
    with pytest.raises(RuntimeError), gpu_lock.hold("transcribe"):
        raise RuntimeError("engine blew up")

    with gpu_lock.hold("synthesize"):
        pass


def test_gpu_lock_busy_logs_a_warning_with_the_operation(
    gpu_lock: GpuLock, speech_logs: pytest.LogCaptureFixture
) -> None:
    with gpu_lock.hold("transcribe"), pytest.raises(GpuBusyError):  # noqa: SIM117
        with gpu_lock.hold("synthesize"):
            pass

    busy = [r for r in speech_logs.records if r.getMessage() == "speech.gpu_lock.busy"]
    assert len(busy) == 1
    assert busy[0].levelno == logging.WARNING
    assert busy[0].__dict__["operation"] == "synthesize"


def test_gpu_lock_acquire_logs_the_wait_in_milliseconds(
    gpu_lock: GpuLock, speech_logs: pytest.LogCaptureFixture
) -> None:
    with gpu_lock.hold("transcribe"):
        pass

    acquired = [r for r in speech_logs.records if r.getMessage() == "speech.gpu_lock.acquired"]
    assert acquired[0].__dict__["wait_ms"] >= 0
    assert acquired[0].__dict__["operation"] == "transcribe"
