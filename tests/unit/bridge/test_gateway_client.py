"""Connecting to the gateway and streaming one run's reply."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from onprem_jarvis.bridge.agent import AgentEvent, ReplyDelta, ReplyFinal, ToolActivity
from onprem_jarvis.bridge.exceptions import (
    GatewayCapabilityError,
    GatewayConnectionError,
    GatewayRequestError,
)

from .fake_gateway import FakeGatewayTransport, chat_message, hello_ok_payload
from .gateway_rig import SESSION, collect, make_client, reply_with


def test_connect_waits_for_challenge_then_sends_connect_with_tool_events() -> None:
    gateway = FakeGatewayTransport()

    async def scenario() -> None:
        client = make_client(gateway)
        await client.connect()
        await client.close()

    asyncio.run(scenario())

    assert gateway.methods()[:2] == ["connect", "sessions.subscribe"]
    connect = gateway.params("connect")
    assert "tool-events" in connect["caps"]
    assert connect["auth"] == {"token": "tok-secret-value"}


def test_connect_without_challenge_times_out_loudly() -> None:
    client = make_client(FakeGatewayTransport(send_challenge=False), timeout_s=0.05)

    with pytest.raises(GatewayConnectionError, match=r"connect\.challenge"):
        asyncio.run(client.connect())


def test_connect_missing_capability_fails_and_closes() -> None:
    gateway = FakeGatewayTransport()
    hello = hello_ok_payload()
    hello["features"]["events"] = ["chat"]
    gateway.handlers["connect"] = lambda _: (True, hello)

    with pytest.raises(GatewayCapabilityError, match="agent"):
        asyncio.run(make_client(gateway).connect())
    assert gateway.closed


def test_connect_rejected_raises_request_error() -> None:
    gateway = FakeGatewayTransport()
    gateway.handlers["connect"] = lambda _: (
        False,
        {"code": "UNAUTHORIZED", "message": "bad token"},
    )

    with pytest.raises(GatewayRequestError, match="UNAUTHORIZED"):
        asyncio.run(make_client(gateway).connect())


def test_connect_logs_server_without_token(logs: pytest.LogCaptureFixture) -> None:
    async def scenario() -> None:
        client = make_client(FakeGatewayTransport())
        await client.connect()
        await client.close()

    asyncio.run(scenario())

    assert "bridge.gateway.connected" in logs.messages
    assert "tok-secret-value" not in logs.text


def test_connect_skips_frames_before_challenge() -> None:
    gateway = FakeGatewayTransport(send_challenge=False)
    gateway.push_event("tick", {"ts": 1})
    gateway.push_event("connect.challenge", {"nonce": "n", "ts": 2})

    hello = asyncio.run(make_client(gateway).connect())

    assert hello.protocol == 4


def test_send_subscribes_session_before_sending_and_streams_reply() -> None:
    gateway = FakeGatewayTransport()
    reply_with(
        gateway,
        ("chat", {"seq": 2, "state": "delta", "deltaText": "Hi", "message": chat_message("Hi")}),
        ("agent", {"seq": 3, "stream": "tool", "data": {"phase": "start", "name": "exec"}}),
        ("chat", {"seq": 5, "state": "delta", "deltaText": "!", "message": chat_message("Hi!")}),
        ("chat", {"seq": 5, "state": "final", "message": chat_message("Hi!")}),
    )

    async def scenario() -> list[AgentEvent]:
        client = make_client(gateway)
        events = await collect(client, "hello there")
        await client.close()
        return events

    events = asyncio.run(scenario())

    assert events == [
        ReplyDelta("Hi"),
        ToolActivity("exec", "start"),
        ReplyDelta("!"),
        ReplyFinal("Hi!"),
    ]
    methods = gateway.methods()
    assert methods.index("sessions.messages.subscribe") < methods.index("chat.send")
    assert gateway.params("sessions.messages.subscribe") == {"key": SESSION}
    send = gateway.params("chat.send")
    assert (send["sessionKey"], send["message"]) == (SESSION, "hello there")
    assert send["idempotencyKey"]


def test_send_subscribes_each_session_once_per_connection() -> None:
    gateway = FakeGatewayTransport()
    reply_with(gateway, ("chat", {"seq": 1, "state": "final"}))

    async def scenario() -> None:
        client = make_client(gateway)
        await collect(client)
        await collect(client)

    asyncio.run(scenario())

    assert gateway.methods().count("sessions.messages.subscribe") == 1
    assert gateway.methods().count("chat.send") == 2


def test_send_ignores_events_for_other_runs() -> None:
    gateway = FakeGatewayTransport()

    def on_request(method: str, params: dict[str, Any]) -> None:
        if method == "chat.send":
            gateway.push_event("chat", {"runId": "someone-else", "seq": 1, "state": "final"})
            gateway.push_event("tick", {"ts": 2})
            gateway.push_raw('{"type":"mystery"}')
            gateway.push_raw("not json")
            gateway.push_event(
                "chat", {"runId": params["idempotencyKey"], "seq": 1, "state": "final"}
            )

    gateway.on_request = on_request

    events = asyncio.run(collect(make_client(gateway)))

    assert events == [ReplyFinal("")]


def test_send_events_without_frame_seq_are_still_routed() -> None:
    gateway = FakeGatewayTransport()

    def on_request(method: str, params: dict[str, Any]) -> None:
        if method == "chat.send":
            frame = {
                "type": "event",
                "event": "chat",
                "payload": {"runId": params["idempotencyKey"], "seq": 1, "state": "final"},
            }
            gateway.push_raw(json.dumps(frame))

    gateway.on_request = on_request

    assert asyncio.run(collect(make_client(gateway))) == [ReplyFinal("")]


def test_send_rejected_raises_request_error() -> None:
    gateway = FakeGatewayTransport()
    gateway.handlers["chat.send"] = lambda _: (
        False,
        {"code": "FORBIDDEN", "message": "missing scope", "retryable": False},
    )

    with pytest.raises(GatewayRequestError, match=r"chat\.send"):
        asyncio.run(collect(make_client(gateway)))


def test_request_error_without_error_body_reports_unknown() -> None:
    gateway = FakeGatewayTransport()
    gateway.handlers["chat.send"] = lambda _: (False, None)

    with pytest.raises(GatewayRequestError, match="UNKNOWN"):
        asyncio.run(collect(make_client(gateway)))
