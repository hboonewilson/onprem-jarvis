"""Refuse an over-long request body before it is buffered anywhere.

The route handlers also bound what they accept, but only once the whole body
exists: multipart uploads land in a temporary file and a JSON body in memory
first. An authenticated caller could therefore spend the machine's disk or RAM
and still be answered with a 413. This middleware reads `Content-Length` and
answers 413 straight away, without ever calling `receive`.

It is a pre-check, not the check: a chunked request declares no length, so the
handlers' own limits stay as the backstop. It is also plain ASGI, for the same
reason `onprem_jarvis.speech.auth` is: `BaseHTTPMiddleware` would buffer the response
and break `Request.is_disconnected`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.types import ASGIApp, Receive, Scope, Send

from onprem_jarvis.core.observability import get_logger, log_fields
from onprem_jarvis.speech.auth import client_of
from onprem_jarvis.speech.errors import ErrorKind, error_response

logger = get_logger(__name__)

#: 413 for a body refused on its declared length, before any of it is read.
REQUEST_TOO_LARGE: Final = ErrorKind(413, "request_too_large", retryable=False)
_ERROR_TYPE: Final = "RequestTooLarge"


class BodyLimit:
    """Refuses a request whose `Content-Length` exceeds that path's limit.

    Args:
        app: The application to wrap.
        limits: Maximum body bytes per path. A path that is absent is not
            pre-checked here; its handler still bounds what it accepts.
    """

    def __init__(self, app: ASGIApp, limits: Mapping[str, int]) -> None:
        self._app = app
        self._limits = dict(limits)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pre-check one HTTP request; anything else passes straight through."""
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        path: str = scope.get("path", "")
        limit = self._limits.get(path)
        declared = _declared_length(Headers(scope=scope))
        if limit is None or declared is None or declared <= limit:
            await self._app(scope, receive, send)
            return
        logger.warning(
            "speech.body.oversized",
            extra=log_fields(path=path, declared_bytes=declared, limit_bytes=limit),
        )
        response = error_response(
            REQUEST_TOO_LARGE,
            f"Request body declares {declared} bytes, over this service's {limit} byte limit "
            f"for {path}. Send a shorter recording or shorter text, or raise the limit on the "
            "speech machine (SPEECH_MAX_UPLOAD_BYTES for uploads).",
            path=path,
            error_type=_ERROR_TYPE,
            client=client_of(Request(scope)),
        )
        await response(scope, receive, send)


def _declared_length(headers: Headers) -> int | None:
    """The request's `Content-Length`, or `None` when it declares none it can trust.

    A missing, malformed or negative value is left to the server and to the
    handlers' own limits, so a chunked body is never refused on a guess.
    """
    raw = headers.get("content-length")
    if raw is None or not raw.strip().isdigit():
        return None
    return int(raw)
