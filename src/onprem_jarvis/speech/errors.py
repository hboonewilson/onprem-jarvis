"""How a failed speech request is reported over HTTP, in one place.

Both the route handlers (`onprem_jarvis.speech.api`) and the token gate
(`onprem_jarvis.speech.auth`) answer with the same `{"error": {code, message,
retryable}}` body, so the shape, the status mapping and the logging live here
rather than being written twice.

Messages name what happened and what to try next. They never echo a request
body, a transcript or a token.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from fastapi.responses import JSONResponse

from onprem_jarvis.core.observability import get_logger, log_fields
from onprem_jarvis.speech.exceptions import (
    EngineFailedError,
    EngineTimeoutError,
    GpuBusyError,
    InvalidSpeechInputError,
    SpeechCancelledError,
    SpeechError,
)

logger = get_logger(__name__)

#: Statuses at or above this are ours to answer for, so they log at ERROR.
FIRST_SERVER_ERROR: Final = 500


@dataclass(frozen=True)
class ErrorKind:
    """How one kind of failure is reported over HTTP."""

    status: int
    code: str
    retryable: bool


ENGINE_ERRORS: Final[tuple[tuple[type[SpeechError], ErrorKind], ...]] = (
    (GpuBusyError, ErrorKind(503, "gpu_busy", retryable=True)),
    (EngineTimeoutError, ErrorKind(504, "engine_timeout", retryable=True)),
    (EngineFailedError, ErrorKind(502, "engine_failed", retryable=True)),
    (InvalidSpeechInputError, ErrorKind(400, "invalid_input", retryable=False)),
    # nginx's "client closed request": nobody is left to read it.
    (SpeechCancelledError, ErrorKind(499, "cancelled", retryable=False)),
)
UNEXPECTED: Final = ErrorKind(500, "speech_error", retryable=False)
INVALID_REQUEST: Final = ErrorKind(422, "invalid_request", retryable=False)
UNAUTHORIZED: Final = ErrorKind(401, "unauthorized", retryable=False)


class RejectedError(InvalidSpeechInputError):
    """A request refused by the HTTP layer, with its own status and code."""

    def __init__(self, message: str, kind: ErrorKind) -> None:
        super().__init__(message)
        self.kind = kind


def kind_of(error: Exception) -> ErrorKind:
    """Find how `error` is reported; the most specific match wins."""
    if isinstance(error, RejectedError):
        return error.kind
    for error_type, kind in ENGINE_ERRORS:
        if isinstance(error, error_type):
            return kind
    return UNEXPECTED


def error_response(
    kind: ErrorKind, message: str, *, path: str, error_type: str, client: str
) -> JSONResponse:
    """Log a failed request by code and caller, and build its JSON body.

    Args:
        kind: Status, code and retryability.
        message: What happened and what to try next. Never a secret.
        path: Request path, for the log line.
        error_type: Exception class name, for the log line.
        client: The calling machine's configured name (`onprem_jarvis.speech.auth`),
            so a queue wait or a rejection can be attributed to one bridge.

    Returns:
        The response to send.
    """
    log = logger.error if kind.status >= FIRST_SERVER_ERROR else logger.warning
    log(
        "speech.request.failed",
        extra=log_fields(
            path=path,
            status=kind.status,
            code=kind.code,
            error_type=error_type,
            client=client,
        ),
    )
    body = {"error": {"code": kind.code, "message": message, "retryable": kind.retryable}}
    return JSONResponse(body, status_code=kind.status)
