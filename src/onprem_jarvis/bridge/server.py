"""The bridge server: static browser files, the `/ws` endpoint and the history API.

Plain HTTP on loopback only; `tailscale serve` terminates HTTPS in front of it,
so no certificate handling lives here. Static files are answered from the
WebSocket server's `process_request` hook, so one port and one dependency serve
both. In v0.2 this module is replaced by an outbound relay link; nothing else
changes.
"""

from __future__ import annotations

import asyncio
import html
import mimetypes
from collections.abc import Callable
from http import HTTPStatus
from pathlib import Path
from typing import Any, Final, Protocol
from urllib.parse import unquote, urlsplit

from websockets.asyncio.server import ServerConnection, serve
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Request, Response

from onprem_jarvis.bridge.exceptions import BrowserDisconnectedError
from onprem_jarvis.bridge.history_api import API_PREFIX, ApiAnswer
from onprem_jarvis.bridge.origins import normalize_origin
from onprem_jarvis.bridge.trust import TrustedProxy, is_loopback
from onprem_jarvis.core.exceptions import ConfigError
from onprem_jarvis.core.observability import get_logger, log_fields, traced

logger = get_logger(__name__)

LOOPBACK: Final = "127.0.0.1"
WS_PATH: Final = "/ws"
HEALTH_PATH: Final = "/healthz"
INDEX: Final = "index.html"
#: Browsers may send a whole recording as one chunk.
MAX_BROWSER_FRAME_BYTES: Final = 16 * 1024 * 1024
_CONTENT_TYPES: Final = {
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    # Not in the slim image's MIME table; web/fonts/ needs it.
    ".woff2": "font/woff2",
}
#: Where the page names its bridge (`BRIDGE_NAME`), which is also the
#: assistant's name: the tab title, and every element marked `data-bridge-name`
#: in `web/index.html` (a test pins that no other "Jarvis" is left there).
_NAME_SLOTS: Final = ("<title>{}</title>", "data-bridge-name>{}<")
_PAGE_DEFAULT_NAME: Final = "Jarvis"
#: Set by `tailscale serve`, which replaces any client-supplied value.
USER_LOGIN_HEADER: Final = "Tailscale-User-Login"
#: Sent on every response. No inline script, so the page loads its module from
#: a file (`web/boot.js`); `media-src` keeps the reply's blob audio playable.
CSP: Final = (
    "default-src 'self'; media-src 'self' blob: data:; object-src 'none'; "
    "base-uri 'none'; frame-ancestors 'none'"
)


class Api(Protocol):
    """Answers `/api/` paths: `HistoryApi`."""

    def answer(self, path: str) -> ApiAnswer | None:
        """The answer for `path`, or `None` if it is not an API path."""


class Session(Protocol):
    """One browser connection's lifetime, e.g. `BrowserSession`."""

    async def run(self) -> None:
        """Serve the connection until it closes."""


SessionFactory = Callable[[ServerConnection], Session]


class WebSocketSink:
    """`FrameSink` over a server-side WebSocket connection.

    Args:
        connection: The browser's connection.
    """

    def __init__(self, connection: ServerConnection) -> None:
        self._connection = connection

    async def send(self, frame: str | bytes) -> None:
        """Send one frame.

        Raises:
            BrowserDisconnectedError: The browser has gone.
        """
        try:
            await self._connection.send(frame)
        except ConnectionClosed as error:
            raise BrowserDisconnectedError("Browser WebSocket closed mid-send.") from error


class BridgeServer:
    """Serves the browser page and its WebSocket.

    Args:
        web_root: Directory of static browser files.
        port: Loopback port to listen on.
        session_factory: Builds the session for each new WebSocket.
        allowed_users: Casefolded tailnet logins allowed to open `/ws` and
            read `/api/`.
        allowed_origins: Origins besides the bridge's own allowed to open
            `/ws`, normalized (`onprem_jarvis.bridge.origins`), e.g. Obsidian's.
        api: Answers `/api/`; `None` when the bridge keeps no history.
        name: What the page calls this bridge: its tab title and header.
        host: Interface to bind. Loopback only: see `Raises`.
        trust_proxy: The front end whose `Tailscale-User-Login` header may be
            believed (`BRIDGE_TRUST_PROXY`). Nothing is trusted by default,
            and then every request needing an identity is refused.

    Raises:
        ConfigError: `host` is reachable from another machine. The identity
            this server authenticates by is a header its front end sets, so
            off loopback anything on the network could set it itself. Put
            `tailscale serve` in front and leave the bind on loopback.
    """

    def __init__(
        self,
        *,
        web_root: Path,
        port: int,
        session_factory: SessionFactory,
        allowed_users: frozenset[str],
        allowed_origins: frozenset[str] = frozenset(),
        api: Api | None = None,
        name: str = _PAGE_DEFAULT_NAME,
        host: str = LOOPBACK,
        trust_proxy: TrustedProxy = TrustedProxy.NONE,
    ) -> None:
        if not is_loopback(host):
            raise ConfigError(
                f"The bridge may only bind loopback, not {host}. It trusts a header its front "
                f"end sets, so any host that can reach the port could forge an identity. Bind "
                f"{LOOPBACK} and publish it with `tailscale serve`."
            )
        self._trust_proxy = trust_proxy
        self._web_root = web_root.resolve()
        self._port = port
        self._factory = session_factory
        self._allowed_users = allowed_users
        self._allowed_origins = allowed_origins
        self._api = api
        self._name = name
        self._host = host

    @traced
    async def serve(self, stop: asyncio.Event) -> None:
        """Listen until `stop` is set."""
        async with serve(
            self.handle,
            self._host,
            self._port,
            process_request=self.process_request,
            max_size=MAX_BROWSER_FRAME_BYTES,
        ):
            logger.info(
                "bridge.server.listening",
                extra=log_fields(
                    host=self._host, port=self._port, trust_proxy=self._trust_proxy.value
                ),
            )
            await stop.wait()
        logger.info("bridge.server.stopped")

    @traced
    async def handle(self, connection: ServerConnection) -> None:
        """Run one browser session to completion."""
        try:
            await self._factory(connection).run()
        except (ConnectionClosed, BrowserDisconnectedError) as error:
            logger.info(
                "bridge.server.connection.dropped", extra=log_fields(error=type(error).__name__)
            )

    def process_request(self, _connection: Any, request: Request) -> Response | None:
        """Answer plain HTTP requests; return None to let `/ws` upgrade.

        The unused first argument is the connection, required by the
        `websockets` hook signature.
        """
        path = unquote(urlsplit(request.path).path)
        if path == WS_PATH:
            return self._check_origin(request.headers) or self._check_user(request.headers)
        if path == HEALTH_PATH:
            return _response(HTTPStatus.OK, b"ok\n", "text/plain")
        if path.startswith(API_PREFIX):
            return self._check_user(request.headers) or self._answer_api(path)
        return self._static(path)

    def _answer_api(self, path: str) -> Response:
        # Same-origin reads only: no CORS headers, so no other site can read these.
        answer = self._api.answer(path) if self._api is not None else None
        if answer is None:
            return _response(
                HTTPStatus.NOT_FOUND, b'{"error": "no history here"}', "application/json"
            )
        return _response(answer.status, answer.body, "application/json", cache="no-store")

    def _check_origin(self, headers: Headers) -> Response | None:
        # Any page open in a tailnet browser could otherwise drive the agent.
        # A missing Origin means a non-browser client, which the user check
        # alone would admit from any process able to reach the port.
        origin = headers.get("Origin")
        hosts = {headers.get("Host"), headers.get("X-Forwarded-Host")} - {None}
        if origin is not None and urlsplit(origin).netloc in hosts:
            return None
        if origin is not None and normalize_origin(origin) in self._allowed_origins:
            return None
        logger.warning(
            "bridge.server.origin.rejected", extra=log_fields(origin=origin, hosts=sorted(hosts))
        )
        return _response(HTTPStatus.FORBIDDEN, b"cross-origin WebSocket refused\n", "text/plain")

    def _check_user(self, headers: Headers) -> Response | None:
        # The agent behind /ws has shell tools; being on the tailnet is not
        # enough. The login itself is PII and is never logged.
        if self._trust_proxy is not TrustedProxy.TAILSCALE:
            # Nothing authenticated this header, so nothing here may read it.
            logger.warning(
                "bridge.server.proxy.untrusted",
                extra=log_fields(trust_proxy=self._trust_proxy.value),
            )
            return _response(
                HTTPStatus.FORBIDDEN,
                b"no trusted front end: set BRIDGE_TRUST_PROXY=tailscale\n",
                "text/plain",
            )
        login = headers.get(USER_LOGIN_HEADER)
        if login is not None and login.strip().casefold() in self._allowed_users:
            return None
        logger.warning(
            "bridge.server.user.rejected", extra=log_fields(identity_present=login is not None)
        )
        return _response(HTTPStatus.FORBIDDEN, b"tailnet user not allowed\n", "text/plain")

    def _static(self, path: str) -> Response:
        candidate = (self._web_root / (path.lstrip("/") or INDEX)).resolve()
        if candidate.is_relative_to(self._web_root) and _is_hidden(
            candidate.relative_to(self._web_root)
        ):
            # Nothing the page needs is dotted; an .env or a .git left in the
            # web root is not the page's to serve.
            logger.warning("bridge.server.static.hidden", extra=log_fields(path=path))
            return _response(HTTPStatus.NOT_FOUND, b"not found\n", "text/plain")
        if not candidate.is_relative_to(self._web_root) or not candidate.is_file():
            logger.info("bridge.server.static.missing", extra=log_fields(path=path))
            return _response(HTTPStatus.NOT_FOUND, b"not found\n", "text/plain")
        content_type = _CONTENT_TYPES.get(candidate.suffix) or (
            mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        )
        body = candidate.read_bytes()
        if candidate.name == INDEX:
            body = _named(body, self._name)
        return _response(HTTPStatus.OK, body, content_type)


def _is_hidden(relative: Path) -> bool:
    """Whether any part of a web-root-relative path is a dotted name."""
    return any(part.startswith(".") for part in relative.parts)


def _named(page: bytes, name: str) -> bytes:
    """The page with this bridge's name, escaped, in its title and marked places."""
    text = page.decode("utf-8")
    for slot in _NAME_SLOTS:
        text = text.replace(slot.format(_PAGE_DEFAULT_NAME), slot.format(html.escape(name)))
    return text.encode("utf-8")


def _response(
    status: HTTPStatus, body: bytes, content_type: str, *, cache: str = "no-cache"
) -> Response:
    headers = Headers(
        {
            "Content-Type": f"{content_type}; charset=utf-8"
            if content_type.startswith("text/")
            else content_type,
            "Content-Length": str(len(body)),
            "Cache-Control": cache,
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": CSP,
            "Referrer-Policy": "no-referrer",
            # The page records from the mic; nothing it embeds has any claim to it.
            "Permissions-Policy": "microphone=(self)",
        }
    )
    return Response(status.value, status.phrase, headers, body)
