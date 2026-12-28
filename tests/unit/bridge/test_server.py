"""Tests for the bridge server: static files, the /ws gate, connection handling."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosedError
from websockets.http11 import Request

from onprem_jarvis.bridge import server as server_module
from onprem_jarvis.bridge.exceptions import BrowserDisconnectedError
from onprem_jarvis.bridge.history_api import ApiAnswer
from onprem_jarvis.bridge.server import BridgeServer, WebSocketSink
from onprem_jarvis.bridge.trust import TrustedProxy
from onprem_jarvis.core.exceptions import ConfigError


@pytest.fixture
def web_root(tmp_path: Path) -> Path:
    (tmp_path / "index.html").write_text("<h1>jarvis</h1>")
    (tmp_path / "app.js").write_text("export {};")
    (tmp_path / "sub").mkdir()
    (tmp_path.parent / "secret.txt").write_text("nope")
    return tmp_path


class NoSessions:
    def __call__(self, connection: Any) -> Any:
        raise AssertionError("no session expected")


def make_server(
    web_root: Path,
    factory: Any = None,
    api: Any = None,
    allowed_origins: frozenset[str] = frozenset(),
    trust_proxy: TrustedProxy = TrustedProxy.TAILSCALE,
) -> BridgeServer:
    return BridgeServer(
        web_root=web_root,
        port=8080,
        session_factory=factory or NoSessions(),
        allowed_users=frozenset({"me@example.com"}),
        allowed_origins=allowed_origins,
        api=api,
        trust_proxy=trust_proxy,
    )


def request(path: str, **headers: str) -> Request:
    return Request(path=path, headers=Headers(**headers))


def test_root_serves_index_html(web_root: Path) -> None:
    response = make_server(web_root).process_request(None, request("/"))

    assert response is not None
    assert response.status_code == 200
    assert response.body == b"<h1>jarvis</h1>"
    assert response.headers["Content-Type"].startswith("text/html")


def test_javascript_served_with_js_type_and_query_ignored(web_root: Path) -> None:
    response = make_server(web_root).process_request(None, request("/app.js?v=3"))

    assert response is not None
    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/javascript")
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_fonts_are_served_as_woff2_even_where_the_os_has_no_type_for_them(
    web_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (web_root / "sub" / "Geist.woff2").write_bytes(b"wOF2")
    # The slim bridge image has no /etc/mime.types, so mimetypes knows no woff2.
    monkeypatch.setattr("mimetypes.guess_type", lambda _name: (None, None))

    response = make_server(web_root).process_request(None, request("/sub/Geist.woff2"))

    assert response is not None
    assert response.status_code == 200
    assert response.headers["Content-Type"] == "font/woff2"


@pytest.mark.parametrize("path", ["/missing.js", "/sub", "/../secret.txt", "/%2e%2e/secret.txt"])
def test_missing_directory_or_traversal_is_404(web_root: Path, path: str) -> None:
    response = make_server(web_root).process_request(None, request(path))

    assert response is not None
    assert response.status_code == 404
    assert b"nope" not in response.body


@pytest.mark.parametrize(
    "path", ["/", "/app.js", "/missing.js", "/healthz"], ids=["page", "script", "missing", "health"]
)
def test_every_response_carries_the_security_headers(web_root: Path, path: str) -> None:
    """A page served without these is one XSS away from a tailnet-wide shell."""
    response = make_server(web_root).process_request(None, request(path))

    assert response is not None
    assert response.headers["Content-Security-Policy"] == (
        "default-src 'self'; media-src 'self' blob: data:; object-src 'none'; "
        "base-uri 'none'; frame-ancestors 'none'"
    )
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["Permissions-Policy"] == "microphone=(self)"


def test_the_policy_allows_no_inline_script_or_other_origin(web_root: Path) -> None:
    response = make_server(web_root).process_request(None, request("/"))

    assert response is not None
    policy = response.headers["Content-Security-Policy"]
    assert "unsafe-inline" not in policy
    assert "unsafe-eval" not in policy


@pytest.mark.parametrize(
    "path", ["/.env", "/.git/config", "/sub/.hidden.js"], ids=["dotfile", "dotdir", "nested"]
)
def test_a_dotfile_under_the_web_root_is_not_served(
    web_root: Path, logs: pytest.LogCaptureFixture, path: str
) -> None:
    """Only the page's own assets belong on the wire, never an .env left beside them."""
    (web_root / ".env").write_text("BRIDGE_TRUST_PROXY=tailscale")
    (web_root / ".git").mkdir()
    (web_root / ".git" / "config").write_text("[core]")
    (web_root / "sub" / ".hidden.js").write_text("export {};")

    response = make_server(web_root).process_request(None, request(path))

    assert response is not None
    assert response.status_code == 404
    assert b"tailscale" not in response.body
    assert "bridge.server.static.hidden" in logs.messages


def test_healthz_reports_ok(web_root: Path) -> None:
    response = make_server(web_root).process_request(None, request("/healthz"))

    assert response is not None
    assert (response.status_code, response.body) == (200, b"ok\n")


#: What `tailscale serve` sends for the user's own browser.
TAILNET = {
    "Host": "gpu-host.tailnet.ts.net",
    "X-Forwarded-Host": "gpu-host.tailnet.ts.net",
    "Origin": "https://gpu-host.tailnet.ts.net",
    "Tailscale-User-Login": "me@example.com",
}


@pytest.mark.parametrize(
    "headers",
    [
        TAILNET,
        {**TAILNET, "Host": "127.0.0.1:8080"},
        {**TAILNET, "Tailscale-User-Login": "Me@Example.COM"},
    ],
    ids=["tailnet", "forwarded-host", "login-case"],
)
def test_ws_allowed_user_same_origin_proceeds_to_upgrade(
    web_root: Path, headers: dict[str, str]
) -> None:
    assert make_server(web_root).process_request(None, request("/ws", **headers)) is None


@pytest.mark.parametrize(
    ("headers", "event"),
    [
        ({**TAILNET, "Origin": "https://evil.example"}, "bridge.server.origin.rejected"),
        ({k: v for k, v in TAILNET.items() if k != "Origin"}, "bridge.server.origin.rejected"),
        ({**TAILNET, "Tailscale-User-Login": "eve@example.com"}, "bridge.server.user.rejected"),
        (
            {k: v for k, v in TAILNET.items() if k != "Tailscale-User-Login"},
            "bridge.server.user.rejected",
        ),
    ],
    ids=["cross-origin", "no-origin", "other-user", "no-identity"],
)
def test_ws_without_same_origin_and_allowed_user_is_forbidden_and_logged(
    web_root: Path, logs: pytest.LogCaptureFixture, headers: dict[str, str], event: str
) -> None:
    response = make_server(web_root).process_request(None, request("/ws", **headers))

    assert response is not None
    assert response.status_code == 403
    assert event in logs.messages


OBSIDIAN_DESKTOP = {**TAILNET, "Origin": "app://obsidian.md"}


def test_ws_from_an_allowed_extra_origin_proceeds_to_upgrade(web_root: Path) -> None:
    server = make_server(web_root, allowed_origins=frozenset({"app://obsidian.md"}))

    assert server.process_request(None, request("/ws", **OBSIDIAN_DESKTOP)) is None


def test_ws_from_an_extra_origin_is_refused_unless_allowed(web_root: Path) -> None:
    response = make_server(web_root).process_request(None, request("/ws", **OBSIDIAN_DESKTOP))

    assert response is not None
    assert response.status_code == 403


def test_ws_from_an_allowed_origin_still_needs_an_allowed_user(web_root: Path) -> None:
    server = make_server(web_root, allowed_origins=frozenset({"app://obsidian.md"}))
    headers = {**OBSIDIAN_DESKTOP, "Tailscale-User-Login": "eve@example.com"}

    response = server.process_request(None, request("/ws", **headers))

    assert response is not None
    assert response.status_code == 403


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "gpu-host.tailnet.ts.net"])
def test_a_server_bound_off_loopback_refuses_to_be_built(web_root: Path, host: str) -> None:
    """Off loopback the identity header is reachable, and forgeable, from the LAN."""
    with pytest.raises(ConfigError, match="loopback"):
        BridgeServer(
            web_root=web_root,
            port=8080,
            session_factory=NoSessions(),
            allowed_users=frozenset({"me@example.com"}),
            trust_proxy=TrustedProxy.TAILSCALE,
            host=host,
        )


@pytest.mark.parametrize("path", ["/ws", "/api/sessions"])
def test_the_identity_header_is_not_believed_until_a_proxy_is_trusted(
    web_root: Path, logs: pytest.LogCaptureFixture, path: str
) -> None:
    """Without BRIDGE_TRUST_PROXY, any local process could forge the header."""
    server = make_server(web_root, api=FakeApi(), trust_proxy=TrustedProxy.NONE)

    response = server.process_request(None, request(path, **TAILNET))

    assert response is not None
    assert response.status_code == 403
    assert "bridge.server.proxy.untrusted" in logs.messages


def test_an_untrusted_proxy_is_reported_without_the_login(
    web_root: Path, logs: pytest.LogCaptureFixture
) -> None:
    make_server(web_root, trust_proxy=TrustedProxy.NONE).process_request(
        None, request("/ws", **TAILNET)
    )

    assert "me@example.com" not in logs.text


def test_ws_user_rejection_never_logs_the_login(
    web_root: Path, logs: pytest.LogCaptureFixture
) -> None:
    make_server(web_root).process_request(
        None, request("/ws", **{**TAILNET, "Tailscale-User-Login": "eve@example.com"})
    )

    assert "eve@example.com" not in logs.text


class FakeSession:
    def __init__(self, error: BaseException | None = None) -> None:
        self.ran = False
        self.error = error

    async def run(self) -> None:
        self.ran = True
        if self.error is not None:
            raise self.error


def test_handle_runs_a_session_per_connection(web_root: Path) -> None:
    session = FakeSession()
    seen: list[Any] = []

    def factory(connection: Any) -> FakeSession:
        seen.append(connection)
        return session

    asyncio.run(make_server(web_root, factory).handle("conn"))  # type: ignore[arg-type]

    assert session.ran
    assert seen == ["conn"]


@pytest.mark.parametrize(
    "error", [ConnectionClosedError(None, None), BrowserDisconnectedError("gone")]
)
def test_handle_closed_connection_is_logged_not_raised(
    web_root: Path, logs: pytest.LogCaptureFixture, error: BaseException
) -> None:
    server = make_server(web_root, lambda _: FakeSession(error))

    asyncio.run(server.handle("conn"))  # type: ignore[arg-type]

    assert "bridge.server.connection.dropped" in logs.messages


def test_serve_listens_on_loopback_until_stopped(
    web_root: Path, monkeypatch: pytest.MonkeyPatch, logs: pytest.LogCaptureFixture
) -> None:
    seen: dict[str, Any] = {}

    @contextlib.asynccontextmanager
    async def fake_serve(handler: Any, host: str, port: int, **kwargs: Any) -> AsyncIterator[None]:
        seen.update(host=host, port=port, **kwargs)
        yield None

    monkeypatch.setattr(server_module, "serve", fake_serve)
    server = make_server(web_root)

    async def scenario() -> None:
        stop = asyncio.Event()
        stop.set()
        await server.serve(stop)

    asyncio.run(scenario())

    assert (seen["host"], seen["port"]) == ("127.0.0.1", 8080)
    assert seen["process_request"] == server.process_request
    assert "bridge.server.listening" in logs.messages


def test_listening_says_which_front_end_is_trusted(
    web_root: Path, monkeypatch: pytest.MonkeyPatch, logs: pytest.LogCaptureFixture
) -> None:
    """A bridge trusting nothing refuses every turn; its log must say why."""

    @contextlib.asynccontextmanager
    async def fake_serve(*_args: Any, **_kwargs: Any) -> AsyncIterator[None]:
        yield None

    monkeypatch.setattr(server_module, "serve", fake_serve)
    server = make_server(web_root, trust_proxy=TrustedProxy.NONE)

    async def scenario() -> None:
        stop = asyncio.Event()
        stop.set()
        await server.serve(stop)

    asyncio.run(scenario())

    listening = next(r for r in logs.records if r.message == "bridge.server.listening")
    assert listening.trust_proxy == "none"


class FakeConnection:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[str | bytes] = []
        self.fail = fail

    async def send(self, frame: str | bytes) -> None:
        if self.fail:
            raise ConnectionClosedError(None, None)
        self.sent.append(frame)


def test_websocket_sink_sends_frames() -> None:
    connection = FakeConnection()

    asyncio.run(WebSocketSink(connection).send("x"))  # type: ignore[arg-type]

    assert connection.sent == ["x"]


def test_websocket_sink_closed_raises_browser_disconnected() -> None:
    with pytest.raises(BrowserDisconnectedError):
        asyncio.run(WebSocketSink(FakeConnection(fail=True)).send(b"x"))  # type: ignore[arg-type]


class FakeApi:
    def __init__(self) -> None:
        self.paths: list[str] = []

    def answer(self, path: str) -> ApiAnswer | None:
        self.paths.append(path)
        return ApiAnswer(HTTPStatus.OK, b'{"ok": true}')


ME = {"Tailscale-User-Login": "Me@Example.com"}


def test_the_api_answers_an_allowed_user_with_json(web_root: Path) -> None:
    api = FakeApi()

    response = make_server(web_root, api=api).process_request(
        None, request("/api/sessions/agent%3Amain%3Avoice/turns", **ME)
    )

    assert response is not None
    assert (response.status_code, response.body) == (200, b'{"ok": true}')
    assert response.headers["Content-Type"] == "application/json"
    assert response.headers["Cache-Control"] == "no-store"
    assert api.paths == ["/api/sessions/agent:main:voice/turns"]


@pytest.mark.parametrize("headers", [{}, {"Tailscale-User-Login": "someone@example.com"}])
def test_the_api_refuses_anyone_but_an_allowed_user(
    web_root: Path, headers: dict[str, str]
) -> None:
    api = FakeApi()

    response = make_server(web_root, api=api).process_request(
        None, request("/api/sessions", **headers)
    )

    assert response is not None and response.status_code == 403
    assert api.paths == []


def test_without_a_history_the_api_is_not_found(web_root: Path) -> None:
    response = make_server(web_root).process_request(None, request("/api/sessions", **ME))

    assert response is not None and response.status_code == 404


def named_server(web_root: Path, name: str) -> BridgeServer:
    (web_root / "index.html").write_text(
        '<title>Jarvis</title><span class="brand-name" data-bridge-name>Jarvis</span>'
        "<p><span data-bridge-name>Jarvis</span> said, as Jarvis</p>"
    )
    return BridgeServer(
        web_root=web_root,
        port=8080,
        session_factory=NoSessions(),
        allowed_users=frozenset(),
        name=name,
    )


def test_the_page_carries_the_bridges_name_wherever_it_is_marked(web_root: Path) -> None:
    response = named_server(web_root, "Relay").process_request(None, request("/"))

    assert response is not None
    assert response.body == (
        b'<title>Relay</title><span class="brand-name" data-bridge-name>Relay</span>'
        b"<p><span data-bridge-name>Relay</span> said, as Jarvis</p>"
    )
    assert response.headers["Content-Length"] == str(len(response.body))


def test_the_bridges_name_is_escaped_into_the_page(web_root: Path) -> None:
    response = named_server(web_root, "<b>&</b>").process_request(None, request("/index.html"))

    assert response is not None
    assert b"<title>&lt;b&gt;&amp;&lt;/b&gt;</title>" in response.body


def test_other_files_are_served_as_they_are(web_root: Path) -> None:
    (web_root / "app.js").write_text("// <title>Jarvis</title>")

    response = named_server(web_root, "Relay").process_request(None, request("/app.js"))

    assert response is not None and b"Jarvis" in response.body


def test_the_real_page_has_no_inline_script_or_style_for_the_policy_to_block() -> None:
    """The CSP forbids both, so anything inline silently stops working."""
    page = (Path(__file__).parents[3] / "web" / "index.html").read_text()

    assert page.count("<script") == page.count('<script type="module" src=')
    assert " style=" not in page
    assert "<style" not in page


def test_the_real_page_marks_every_place_the_name_goes() -> None:
    """If index.html is edited, the name must still have somewhere to go."""
    page = (Path(__file__).parents[3] / "web" / "index.html").read_text()

    assert page.count("<title>Jarvis</title>") == 1
    assert page.count('<span class="brand-name" data-bridge-name>Jarvis</span>') == 1
    # Everywhere else the page says the name, it is marked to be replaced too.
    assert page.count("Jarvis") == 1 + page.count("data-bridge-name>Jarvis<")
