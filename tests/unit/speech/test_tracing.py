"""Request identity reaches blocking work, streams, refusals and cancellation."""

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from starlette.types import Message, Receive, Scope, Send

from onprem_jarvis.core.correlation import CORRELATION_HEADER, REQUEST_HEADER, correlation_fields
from onprem_jarvis.speech.tracing import SpeechTracing


def test_speech_request_adopts_remote_trace_and_returns_ids(
    client: TestClient, spans: InMemorySpanExporter
) -> None:
    parent = "00-" + "a" * 32 + "-" + "b" * 16 + "-01"
    response = client.post(
        "/v1/audio/speech/segments",
        json={"text": "Hello."},
        headers={"traceparent": parent, CORRELATION_HEADER: "c" * 32, REQUEST_HEADER: "d" * 32},
    )
    assert response.status_code == 200
    assert response.headers[REQUEST_HEADER] == "d" * 32
    assert response.headers[CORRELATION_HEADER] == "c" * 32
    server = next(s for s in spans.get_finished_spans() if s.name == "speech.http.request")
    assert server.context is not None and server.context.trace_id == int("a" * 32, 16)
    assert server.parent is not None and server.parent.span_id == int("b" * 16, 16)


async def receive() -> Message:
    return {"type": "http.disconnect"}


async def send(message: Message) -> None:
    pass


async def _concurrent_scenario(rows: list[dict[str, object]]) -> None:
    entered = asyncio.Event()
    never = asyncio.Event()

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["path"] == "/cancel":
            entered.set()
            try:
                await never.wait()
            finally:
                rows.append({**correlation_fields(), "cancelled": True})
        else:
            fields = await asyncio.to_thread(correlation_fields)
            rows.append({**fields, "cancelled": False})
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

    middleware = SpeechTracing(app)

    def headers(value: str) -> list[tuple[bytes, bytes]]:
        return [(REQUEST_HEADER.encode(), value.encode())]

    task = asyncio.create_task(
        middleware({"type": "http", "path": "/cancel", "headers": headers("a" * 32)}, receive, send)
    )
    await entered.wait()
    await middleware({"type": "http", "path": "/ok", "headers": headers("b" * 32)}, receive, send)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert correlation_fields() == {}


def test_concurrent_stream_cancellation_retains_request_identity(
    spans: InMemorySpanExporter,
) -> None:
    rows: list[dict[str, object]] = []

    asyncio.run(_concurrent_scenario(rows))
    assert {r["request_id"] for r in rows if r["cancelled"]} == {"a" * 32}
    assert {r["request_id"] for r in rows if not r["cancelled"]} == {"b" * 32}


def test_validation_failure_logs_ids_without_raw_payload(
    client: TestClient, speech_logs: pytest.LogCaptureFixture
) -> None:
    response = client.post(
        "/v1/audio/speech",
        json={"text": "private words", "voice": "invalid"},
        headers={REQUEST_HEADER: "e" * 32},
    )
    assert response.status_code == 400
    assert response.headers[REQUEST_HEADER] == "e" * 32
    assert "private words" not in speech_logs.text


def test_disconnect_is_logged_even_when_streaming_app_returns_normally(
    speech_logs: pytest.LogCaptureFixture,
) -> None:
    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        assert (await receive())["type"] == "http.disconnect"

    async def receive() -> Message:
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        pass

    asyncio.run(SpeechTracing(app)({"type": "http", "headers": []}, receive, send))
    [record] = [r for r in speech_logs.records if r.getMessage() == "speech.request.finished"]
    assert record.outcome == "disconnected"
    assert len(record.request_id) == 32


def test_disconnect_after_complete_delivery_does_not_mark_success_as_cancelled(
    speech_logs: pytest.LogCaptureFixture,
) -> None:
    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"complete"})
        await receive()

    async def receive() -> Message:
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        pass

    asyncio.run(SpeechTracing(app)({"type": "http", "headers": []}, receive, send))
    [record] = [r for r in speech_logs.records if r.getMessage() == "speech.request.finished"]
    assert record.outcome == "ok"


def test_bridge_client_and_speech_share_request_and_trace(
    client: TestClient, spans: InMemorySpanExporter
) -> None:
    from onprem_jarvis.bridge.speech_client import SpeechClient
    from onprem_jarvis.bridge.speech_http import SpeechHttp
    from onprem_jarvis.core.correlation import correlation_scope

    # Run over the real ASGI middleware stack, with the existing fake engine.
    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=client.app)) as http:
            speech = SpeechClient(
                SpeechHttp(http, client_name="bridge"),
                stt_url="http://speech/v1/audio/transcriptions",
                tts_url="http://speech/v1/audio/speech",
                voice="Aiden",
            )
            with correlation_scope("f" * 32):
                assert len([s async for s in speech.synthesize_segments("Hello.")]) == 2

    asyncio.run(run())
    finished = spans.get_finished_spans()
    server = next(s for s in finished if s.name == "speech.http.request")
    outbound = next(s for s in finished if s.name == "bridge.speech.synthesize_segments")
    assert server.parent is not None and outbound.context is not None
    assert server.parent.span_id == outbound.context.span_id
    assert server.context is not None and server.context.trace_id == outbound.context.trace_id
    assert server.attributes is not None and outbound.attributes is not None
    assert server.attributes["request_id"] == outbound.attributes["request_id"]
    assert server.attributes["correlation_id"] == "f" * 32
