"""The token gate in front of the speech service, for calls from another machine.

Loopback used to be the authentication: the bridge ran beside the service. Once
`tailscale serve` fronts the service so a second machine's bridge can reach it,
every route but `/health` needs a shared bearer token. See
`docs/plans/completed/plan-remote-speech.md`.

This is plain ASGI middleware, not a Starlette `BaseHTTPMiddleware`: that one
buffers the response and breaks `Request.is_disconnected`, which is how
`/v1/audio/speech` and its segment stream notice an abandoned turn.

The gate also records the caller's configured name, so a queue wait or a
rejection can be attributed to one bridge. Tokens are never logged.
"""

from __future__ import annotations

import hmac
import time
from typing import Final

from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from onprem_jarvis.core.env import is_client_name
from onprem_jarvis.core.observability import get_logger, log_fields
from onprem_jarvis.speech.errors import UNAUTHORIZED, error_response

logger = get_logger(__name__)

#: Header naming the calling machine, e.g. `relay` or `gpu-host`. A name, never an
#: address: addresses are tailnet topology and change.
CLIENT_HEADER: Final = "x-jarvis-client"
#: Served without a token: liveness must work for anything that can reach the
#: port, including `tailscale serve`'s own probing and a bare `curl`.
OPEN_PATHS: Final = frozenset({"/health"})
UNKNOWN_CLIENT: Final = "unknown"
_BEARER_PREFIX: Final = "bearer "
_MISSING_TOKEN: Final = (
    "This speech service requires a bearer token. Send `Authorization: Bearer "
    "<SPEECH_API_TOKEN>`; the value is the one in this machine's speech .env."
)
_WRONG_TOKEN: Final = (
    "The bearer token presented is not this service's SPEECH_API_TOKEN. Copy the value from "
    "the speech machine's .env into the calling bridge's SPEECH_API_TOKEN."
)


def client_name(raw: str | None) -> str:
    """Sanitise a caller-supplied client name.

    Anything absent, over-long or outside `[A-Za-z0-9._-]` becomes `unknown`,
    so a header cannot inject whitespace or newlines into a log line.
    """
    if raw is None:
        return UNKNOWN_CLIENT
    name = raw.strip()
    return name if is_client_name(name) else UNKNOWN_CLIENT


def client_of(request: Request) -> str:
    """The caller name this request's gate recorded, or `unknown` without a gate."""
    state = request.scope.get("state") or {}
    name = state.get("client", UNKNOWN_CLIENT)
    return name if isinstance(name, str) else UNKNOWN_CLIENT


class TokenGate:
    """Checks the shared bearer token and names the caller, as ASGI middleware.

    Args:
        app: The application to wrap.
        token: The token every call must present. `None` leaves every route
            open, which is only safe while the service is loopback-only.
        open_paths: Paths served without a token.
    """

    def __init__(
        self, app: ASGIApp, token: str | None, open_paths: frozenset[str] = OPEN_PATHS
    ) -> None:
        self._app = app
        # Encoded once, up front: `hmac.compare_digest` refuses non-ASCII `str`,
        # so an exotic header would otherwise be a TypeError, not a 401.
        self._token = None if token is None else token.encode("utf-8")
        self._open_paths = open_paths

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Gate one HTTP request; lifespan and anything else passes straight through."""
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        client = client_name(headers.get(CLIENT_HEADER))
        scope.setdefault("state", {})["client"] = client
        path: str = scope.get("path", "")
        refusal = self._refusal(headers, path)
        if refusal is not None:
            response = error_response(
                UNAUTHORIZED, refusal, path=path, error_type="Unauthorized", client=client
            )
            await response(scope, receive, send)
            return
        await self._app(scope, receive, _logged_send(send, path, client))

    def _refusal(self, headers: Headers, path: str) -> str | None:
        """Why this request is refused, or `None` to let it through."""
        if self._token is None or path in self._open_paths:
            return None
        presented = _bearer(headers.get("authorization"))
        if presented is None:
            return _MISSING_TOKEN
        if not hmac.compare_digest(presented, self._token):
            return _WRONG_TOKEN
        return None


def _bearer(header: str | None) -> bytes | None:
    """The token bytes out of an `Authorization: Bearer <token>` header, if it is one.

    Starlette hands over the header latin-1 decoded, so encoding it back with
    latin-1 recovers exactly the bytes the caller sent, whatever they were.
    """
    if header is None or not header.lower().startswith(_BEARER_PREFIX):
        return None
    presented = header[len(_BEARER_PREFIX) :].strip()
    return presented.encode("latin-1", errors="replace") if presented else None


def _logged_send(send: Send, path: str, client: str) -> Send:
    """Wrap `send` so each served request logs its status, caller and duration."""
    started = time.monotonic()
    status = 0

    async def logged(message: Message) -> None:
        nonlocal status
        if message["type"] == "http.response.start":
            status = int(message["status"])
        await send(message)
        if message["type"] == "http.response.body" and not message.get("more_body", False):
            logger.info(
                "speech.request.served",
                extra=log_fields(
                    path=path,
                    status=status,
                    client=client,
                    wall_seconds=time.monotonic() - started,
                ),
            )

    return logged
