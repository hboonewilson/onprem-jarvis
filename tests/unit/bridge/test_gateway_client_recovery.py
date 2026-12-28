"""Gateway client recovery: timeouts, drops, frame gaps, abort and health."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from onprem_jarvis.bridge.agent import AgentEvent, ReplyFinal
from onprem_jarvis.bridge.exceptions import (
    GatewayConnectionError,
)
from onprem_jarvis.core.exceptions import OperationTimeoutError

from .fake_gateway import FakeGatewayTransport, chat_message
from .gateway_rig import SESSION, collect, make_client, reply_with


def test_send_request_without_response_times_out() -> None:
    gateway = FakeGatewayTransport()
    gateway.silent_methods.add("chat.send")

    with pytest.raises(OperationTimeoutError, match=r"chat\.send"):
        asyncio.run(collect(make_client(gateway, timeout_s=0.05)))


def test_connect_without_connect_response_times_out_and_closes() -> None:
    gateway = FakeGatewayTransport()
    gateway.silent_methods.add("connect")

    async def scenario() -> None:
        # The outer guard turns a hang into a failure instead of a stuck suite.
        await asyncio.wait_for(make_client(gateway, timeout_s=0.05).connect(), 2.0)

    with pytest.raises(GatewayConnectionError, match="connect"):
        asyncio.run(scenario())
    assert gateway.closed


def test_connect_challenge_and_response_share_one_deadline() -> None:
    gateway = FakeGatewayTransport(send_challenge=False)

    async def scenario() -> None:
        client = make_client(gateway, timeout_s=0.2)
        connecting = asyncio.create_task(client.connect())
        await asyncio.sleep(0.15)
        gateway.silent_methods.add("connect")
        gateway.push_event("connect.challenge", {"nonce": "n-1", "ts": 1})
        loop = asyncio.get_running_loop()
        started = loop.time()
        with pytest.raises(GatewayConnectionError):
            await asyncio.wait_for(connecting, 2.0)
        # Only what is left of the 0.2 s budget, not a fresh 0.2 s.
        assert loop.time() - started < 0.15

    asyncio.run(scenario())


def test_send_run_without_events_times_out() -> None:
    with pytest.raises(OperationTimeoutError, match="no events"):
        asyncio.run(collect(make_client(FakeGatewayTransport(), timeout_s=0.05)))


def test_send_connection_drop_mid_run_raises_connection_error() -> None:
    gateway = FakeGatewayTransport()

    def on_request(method: str, params: dict[str, Any]) -> None:
        if method == "chat.send":
            gateway.drop_connection()

    gateway.on_request = on_request

    with pytest.raises(GatewayConnectionError):
        asyncio.run(collect(make_client(gateway)))


def test_send_after_drop_reconnects() -> None:
    first, second = FakeGatewayTransport(), FakeGatewayTransport()
    reply_with(second, ("chat", {"seq": 1, "state": "final", "message": chat_message("ok")}))

    async def scenario() -> list[AgentEvent]:
        client = make_client(first, second)
        await client.connect()
        first.drop_connection()
        await asyncio.sleep(0)
        return await collect(client)

    assert asyncio.run(scenario()) == [ReplyFinal("ok")]
    assert "connect" in second.methods()


def test_send_frame_gap_reloads_history_and_recovers_missed_final(
    logs: pytest.LogCaptureFixture,
) -> None:
    gateway = FakeGatewayTransport()
    gateway.handlers["chat.history"] = lambda _: (
        True,
        {
            "messages": [
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": "Recovered."},
            ]
        },
    )

    def on_request(method: str, params: dict[str, Any]) -> None:
        if method == "chat.send":
            gateway.push_event("tick", {"ts": 1})
            # The final was lost in transit; the next frame arrives two seqs later.
            gateway.push_event("tick", {"ts": 2}, skip_seq=2)

    gateway.on_request = on_request

    events = asyncio.run(collect(make_client(gateway)))

    assert events == [ReplyFinal("Recovered.")]
    assert gateway.params("chat.history")["sessionKey"] == SESSION
    assert "bridge.gateway.frames.gap" in logs.messages


def test_send_frame_gap_history_failure_is_logged_not_fatal(
    logs: pytest.LogCaptureFixture,
) -> None:
    gateway = FakeGatewayTransport()
    gateway.handlers["chat.history"] = lambda _: (False, {"code": "UNAVAILABLE", "message": "x"})

    def on_request(method: str, params: dict[str, Any]) -> None:
        if method == "chat.send":
            gateway.push_event("tick", {"ts": 1})
            gateway.push_event("tick", {"ts": 2}, skip_seq=1)
        if method == "chat.history":
            run_id = gateway.params("chat.send")["idempotencyKey"]
            gateway.push_event("chat", {"runId": run_id, "seq": 1, "state": "final"})

    gateway.on_request = on_request

    assert asyncio.run(collect(make_client(gateway))) == [ReplyFinal("")]
    assert "bridge.gateway.history.failed" in logs.messages


def test_abort_sends_chat_abort_with_active_run() -> None:
    gateway = FakeGatewayTransport()
    seen: list[dict[str, Any]] = []

    async def scenario() -> None:
        client = make_client(gateway)
        stream = client.send(SESSION, "long task")

        async def first_event() -> AgentEvent:
            return await anext(stream)

        consumer = asyncio.create_task(first_event())
        while "chat.send" not in gateway.methods():
            await asyncio.sleep(0)
        await client.abort(SESSION)
        seen.append(gateway.params("chat.abort"))
        consumer.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await consumer

    asyncio.run(scenario())

    assert seen[0]["sessionKey"] == SESSION
    assert seen[0]["runId"] == gateway.params("chat.send")["idempotencyKey"]


def test_abort_with_no_active_run_aborts_session() -> None:
    gateway = FakeGatewayTransport()

    async def scenario() -> None:
        client = make_client(gateway)
        await client.connect()
        await client.abort(SESSION)

    asyncio.run(scenario())

    assert gateway.params("chat.abort") == {"sessionKey": SESSION}


def test_abort_while_disconnected_raises_connection_error() -> None:
    with pytest.raises(GatewayConnectionError, match=r"chat\.abort"):
        asyncio.run(make_client().abort(SESSION))


def test_abort_is_traced(spans: InMemorySpanExporter) -> None:
    async def scenario() -> None:
        client = make_client(FakeGatewayTransport())
        await client.connect()
        await client.abort(SESSION)

    asyncio.run(scenario())

    assert "bridge.gateway_client.GatewayClient.abort" in [
        s.name for s in spans.get_finished_spans()
    ]


def test_health_true_when_gateway_reports_ok() -> None:
    assert asyncio.run(make_client(FakeGatewayTransport()).health()) is True


def test_health_false_when_gateway_unreachable(logs: pytest.LogCaptureFixture) -> None:
    assert asyncio.run(make_client().health()) is False
    assert "bridge.gateway.health.failed" in logs.messages


def test_health_false_when_gateway_not_ok() -> None:
    gateway = FakeGatewayTransport()
    gateway.handlers["health"] = lambda _: (True, {"ok": False})

    assert asyncio.run(make_client(gateway).health()) is False


def test_skills_status_returns_the_gateways_answer() -> None:
    gateway = FakeGatewayTransport()
    gateway.handlers["skills.status"] = lambda _: (True, {"skills": [{"name": "weather"}]})

    assert asyncio.run(make_client(gateway).skills_status()) == {"skills": [{"name": "weather"}]}


def test_skills_status_of_an_unexpected_shape_is_empty() -> None:
    gateway = FakeGatewayTransport()
    gateway.handlers["skills.status"] = lambda _: (True, ["not", "a", "mapping"])

    assert asyncio.run(make_client(gateway).skills_status()) == {}


def test_close_without_connect_is_safe() -> None:
    asyncio.run(make_client().close())


def test_reader_crash_fails_pending_request_promptly() -> None:
    gateway = FakeGatewayTransport()
    gateway.silent_methods.add("health")

    async def scenario() -> None:
        client = make_client(gateway, timeout_s=1.0)
        await client.connect()
        checking = asyncio.create_task(client.health())
        await asyncio.sleep(0)
        gateway.push_error(RuntimeError("decoder bug"))
        # False because the request failed, not because 1 s ran out.
        assert await asyncio.wait_for(checking, 0.5) is False

    asyncio.run(scenario())


def test_reader_crash_is_logged_closes_transport_and_reconnects(
    logs: pytest.LogCaptureFixture,
) -> None:
    first, second = FakeGatewayTransport(), FakeGatewayTransport()

    async def scenario() -> bool:
        client = make_client(first, second)
        await client.connect()
        first.push_error(UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"))
        await asyncio.sleep(0)
        return await client.health()

    assert asyncio.run(scenario()) is True
    assert first.closed
    assert "connect" in second.methods()
    assert "bridge.gateway.reader.failed" in logs.messages
