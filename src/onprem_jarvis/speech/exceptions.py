"""Errors raised by the speech service.

Each one also inherits the matching `onprem_jarvis.core` category, so a caller can
catch by kind (timeout, upstream) or by module (`SpeechError`).
"""

from __future__ import annotations

from onprem_jarvis.core.exceptions import JarvisError, OperationTimeoutError, UpstreamError


class SpeechError(JarvisError):
    """Base class for every speech service error."""


class InvalidSpeechInputError(SpeechError):
    """The caller sent audio or text this service cannot accept."""


class GpuBusyError(SpeechError, OperationTimeoutError):
    """The GPU stayed busy for longer than the configured wait budget."""


class EngineTimeoutError(SpeechError, OperationTimeoutError):
    """A reference script ran past its timeout and was killed."""


class EngineFailedError(SpeechError, UpstreamError):
    """A reference script exited non-zero or produced no usable output."""


class SpeechCancelledError(SpeechError):
    """The caller went away, so the work was dropped or stopped part-way."""
