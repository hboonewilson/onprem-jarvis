"""Tests for `onprem_jarvis.speech.exceptions`."""

from __future__ import annotations

import pytest

from onprem_jarvis.core.exceptions import JarvisError, OperationTimeoutError, UpstreamError
from onprem_jarvis.speech.exceptions import (
    EngineFailedError,
    EngineTimeoutError,
    GpuBusyError,
    InvalidSpeechInputError,
    SpeechError,
)


@pytest.mark.parametrize(
    ("error", "core_base"),
    [
        (GpuBusyError, OperationTimeoutError),
        (EngineTimeoutError, OperationTimeoutError),
        (EngineFailedError, UpstreamError),
        (InvalidSpeechInputError, JarvisError),
    ],
)
def test_speech_errors_are_catchable_as_speech_and_core_errors(
    error: type[SpeechError], core_base: type[JarvisError]
) -> None:
    assert issubclass(error, SpeechError)
    assert issubclass(error, core_base)
