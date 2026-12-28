"""Tests for the speech service's shared-token gate."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.types import Message, Receive, Scope, Send

from onprem_jarvis.speech.api import create_app
from onprem_jarvis.speech.auth import CLIENT_HEADER, UNKNOWN_CLIENT, TokenGate, client_name
from onprem_jarvis.speech.config import SpeechConfig
from onprem_jarvis.speech.readiness import ReadinessProbe

from .conftest import FakeEngine

TOKEN = "speech-tok-abcdef123456"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def authed_client(config: SpeechConfig, engine: FakeEngine, ready_path: Path) -> TestClient:
    """A client of a service that requires the shared token."""
    app = create_app(
        SpeechConfig(**{**vars(config), "api_token": TOKEN}),
        engine,
        ReadinessProbe({"asset": ready_path}),
    )
    return TestClient(app)


def _speak(client: TestClient, **kwargs: object) -> object:
    return client.post("/v1/audio/speech", json={"text": "Hello there."}, **kwargs)


def test_health_is_served_without_a_token(authed_client: TestClient) -> None:
    response = authed_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_without_a_token_is_refused(authed_client: TestClient) -> None:
    assert authed_client.get("/ready").status_code == 401


def test_speech_without_a_token_is_refused_before_the_engine(
    authed_client: TestClient, engine: FakeEngine
) -> None:
    response = _speak(authed_client)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert response.json()["error"]["retryable"] is False
    assert engine.synthesized == []


def test_transcriptions_without_a_token_is_refused(authed_client: TestClient) -> None:
    response = authed_client.post(
        "/v1/audio/transcriptions", files={"file": ("clip.ogg", b"OggS", "audio/ogg")}
    )

    assert response.status_code == 401


def test_speech_with_the_wrong_token_is_refused(authed_client: TestClient) -> None:
    response = _speak(authed_client, headers={"Authorization": f"Bearer {TOKEN[:-1]}x"})

    assert response.status_code == 401


def test_a_non_ascii_token_is_refused_not_crashed_on(authed_client: TestClient) -> None:
    """`hmac.compare_digest` on `str` raises TypeError outside ASCII: compare bytes."""
    # Bytes, because a header is bytes on the wire and httpx refuses non-ASCII `str`.
    header = "Bearer tökenü-nöt-ascii".encode()
    response = _speak(authed_client, headers={b"Authorization": header})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_a_non_ascii_token_matches_the_bytes_the_caller_sent(
    config: SpeechConfig, engine: FakeEngine, ready_path: Path
) -> None:
    """A token with non-ASCII characters still authenticates, byte for byte."""
    token = "pässwörd-" + "a" * 24
    app = create_app(
        SpeechConfig(**{**vars(config), "api_token": token}),
        engine,
        ReadinessProbe({"asset": ready_path}),
    )
    client = TestClient(app)

    response = _speak(client, headers={b"Authorization": f"Bearer {token}".encode()})

    assert response.status_code == 200


def test_a_token_without_the_bearer_scheme_is_refused(authed_client: TestClient) -> None:
    response = _speak(authed_client, headers={"Authorization": TOKEN})

    assert response.status_code == 401


def test_speech_with_the_token_is_served(authed_client: TestClient, engine: FakeEngine) -> None:
    response = _speak(authed_client, headers=AUTH)

    assert response.status_code == 200
    assert engine.synthesized == [("Hello there.", "Aiden")]


def test_the_bearer_scheme_is_matched_case_insensitively(authed_client: TestClient) -> None:
    response = _speak(authed_client, headers={"Authorization": f"bearer {TOKEN}"})

    assert response.status_code == 200


def test_a_refusal_never_logs_the_presented_token(
    authed_client: TestClient, speech_logs: pytest.LogCaptureFixture
) -> None:
    _speak(authed_client, headers={"Authorization": "Bearer wrong-but-secret-value"})

    assert "speech.request.failed" in speech_logs.messages
    assert "wrong-but-secret-value" not in speech_logs.text
    assert TOKEN not in speech_logs.text


def test_a_refusal_is_attributed_to_the_caller(
    authed_client: TestClient, speech_logs: pytest.LogCaptureFixture
) -> None:
    _speak(authed_client, headers={CLIENT_HEADER: "pi"})

    failed = next(r for r in speech_logs.records if r.getMessage() == "speech.request.failed")
    assert failed.client == "pi"
    assert failed.status == 401


def test_a_served_request_logs_its_status_and_caller(
    authed_client: TestClient, speech_logs: pytest.LogCaptureFixture
) -> None:
    _speak(authed_client, headers={**AUTH, CLIENT_HEADER: "pi"})

    served = next(r for r in speech_logs.records if r.getMessage() == "speech.request.served")
    assert (served.client, served.status, served.path) == ("pi", 200, "/v1/audio/speech")
    assert served.wall_seconds >= 0


def test_a_request_without_the_client_header_is_logged_as_unknown(
    client: TestClient, speech_logs: pytest.LogCaptureFixture
) -> None:
    client.get("/health")

    served = next(r for r in speech_logs.records if r.getMessage() == "speech.request.served")
    assert served.client == UNKNOWN_CLIENT


def test_a_service_without_a_token_serves_every_route(
    client: TestClient, engine: FakeEngine
) -> None:
    assert client.get("/ready").status_code == 200
    assert _speak(client).status_code == 200
    assert engine.synthesized == [("Hello there.", "Aiden")]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("pi", "pi"),
        ("  gpu-host  ", "gpu-host"),
        ("pi-1_a.b", "pi-1_a.b"),
        (None, UNKNOWN_CLIENT),
        ("", UNKNOWN_CLIENT),
        ("relay host", UNKNOWN_CLIENT),
        ("pi\nstatus=200", UNKNOWN_CLIENT),
        ("x" * 33, UNKNOWN_CLIENT),
    ],
)
def test_client_name_keeps_only_short_plain_names(raw: str | None, expected: str) -> None:
    assert client_name(raw) == expected


def test_the_gate_still_lets_a_route_see_the_client_hang_up() -> None:
    """The reason this is plain ASGI.

    `BaseHTTPMiddleware` buffers the response and `Request.is_disconnected`
    stops reporting a hang-up, which is the only way `/v1/audio/speech` and its
    segment stream notice an abandoned turn. Nothing else in the suite would
    catch that regression, because the disconnect path is tested further down.
    """
    seen: list[bool] = []

    async def inner(scope: Scope, receive: Receive, send: Send) -> None:
        seen.append(await Request(scope, receive).is_disconnected())
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def receive() -> Message:
        return {"type": "http.disconnect"}

    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    scope: Scope = {"type": "http", "path": "/v1/audio/speech", "method": "POST", "headers": []}
    asyncio.run(TokenGate(inner, None)(scope, receive, send))

    assert seen == [True]
    assert [m["type"] for m in sent] == ["http.response.start", "http.response.body"]


def test_the_gate_passes_lifespan_through_untouched() -> None:
    seen: list[str] = []

    async def inner(scope: Scope, receive: Receive, send: Send) -> None:
        seen.append(scope["type"])

    async def nothing() -> Message:  # pragma: no cover - never awaited
        return {"type": "lifespan.startup"}

    async def send(message: Message) -> None:  # pragma: no cover - never called
        pass

    asyncio.run(TokenGate(inner, TOKEN)({"type": "lifespan"}, nothing, send))

    assert seen == ["lifespan"]
