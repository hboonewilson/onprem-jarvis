"""Tests for OpenClaw gateway frame parsing and building."""

from __future__ import annotations

import json
import sys

import pytest

from onprem_jarvis.bridge.exceptions import GatewayCapabilityError, GatewayError
from onprem_jarvis.bridge.gateway_frames import (
    REQUIRED_EVENTS,
    REQUIRED_METHODS,
    EventFrame,
    ResponseFrame,
    connect_params,
    parse_frame,
    parse_hello_ok,
    request_frame,
)


def hello_ok(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "type": "hello-ok",
        "protocol": 4,
        "server": {"version": "2026.8.2", "connId": "c-1"},
        "features": {"methods": list(REQUIRED_METHODS), "events": list(REQUIRED_EVENTS)},
        "snapshot": {},
        "auth": {"role": "operator", "scopes": ["operator.read", "operator.write"]},
        "policy": {"tickIntervalMs": 30000},
    }
    body.update(overrides)
    return body


def test_connect_params_include_tool_events_cap_and_backend_identity() -> None:
    params = connect_params(token="tok", version="0.1.0")

    assert "tool-events" in params["caps"]
    assert params["client"] == {
        "id": "gateway-client",
        "version": "0.1.0",
        "platform": sys.platform,
        "mode": "backend",
    }
    assert params["minProtocol"] == params["maxProtocol"] == 4
    assert params["role"] == "operator"
    assert params["scopes"] == ["operator.read", "operator.write"]
    assert params["auth"] == {"token": "tok"}
    assert "device" not in params


def test_request_frame_renders_req_envelope() -> None:
    frame = json.loads(request_frame("7", "chat.abort", {"sessionKey": "s"}))

    assert frame == {
        "type": "req",
        "id": "7",
        "method": "chat.abort",
        "params": {"sessionKey": "s"},
    }


def test_parse_frame_response_ok() -> None:
    frame = parse_frame('{"type":"res","id":"1","ok":true,"payload":{"runId":"r"},"extra":1}')

    assert frame == ResponseFrame(type="res", id="1", ok=True, payload={"runId": "r"})


def test_parse_frame_response_error_shape() -> None:
    frame = parse_frame(
        '{"type":"res","id":"2","ok":false,"error":{"code":"FORBIDDEN","message":"m",'
        '"retryable":true,"details":{"missingScope":"operator.write"}}}'
    )

    assert isinstance(frame, ResponseFrame)
    assert frame.error is not None
    assert (frame.error.code, frame.error.retryable) == ("FORBIDDEN", True)


def test_parse_frame_event_with_connection_seq() -> None:
    frame = parse_frame(b'{"type":"event","event":"tick","payload":{"ts":1},"seq":9}')

    assert frame == EventFrame(type="event", event="tick", payload={"ts": 1}, seq=9)


def test_parse_frame_unknown_type_returns_none() -> None:
    assert parse_frame('{"type":"future-thing","x":1}') is None


@pytest.mark.parametrize("raw", ["not json", "[]", '{"type":"res"}'])
def test_parse_frame_malformed_raises_gateway_error(raw: str) -> None:
    with pytest.raises(GatewayError):
        parse_frame(raw)


def test_parse_hello_ok_valid_returns_model() -> None:
    hello = parse_hello_ok(hello_ok())

    assert hello.server.version == "2026.8.2"
    assert hello.policy.tick_interval_ms == 30000


def test_parse_hello_ok_missing_method_fails_loudly_naming_it() -> None:
    methods = [m for m in REQUIRED_METHODS if m != "chat.abort"]
    body = hello_ok(features={"methods": methods, "events": list(REQUIRED_EVENTS)})

    with pytest.raises(GatewayCapabilityError, match=r"chat\.abort"):
        parse_hello_ok(body)


def test_parse_hello_ok_missing_event_fails_loudly_naming_it() -> None:
    body = hello_ok(features={"methods": list(REQUIRED_METHODS), "events": ["tick"]})

    with pytest.raises(GatewayCapabilityError, match="chat"):
        parse_hello_ok(body)


def test_parse_hello_ok_wrong_protocol_fails() -> None:
    with pytest.raises(GatewayCapabilityError, match="protocol 5"):
        parse_hello_ok(hello_ok(protocol=5))


def test_parse_hello_ok_not_hello_raises() -> None:
    with pytest.raises(GatewayError, match="hello-ok"):
        parse_hello_ok({"type": "other"})


def test_required_capabilities_cover_the_bridge_contract() -> None:
    assert {"chat.send", "chat.abort", "chat.history", "sessions.subscribe"} <= set(
        REQUIRED_METHODS
    )
    assert {"chat", "agent"} <= set(REQUIRED_EVENTS)
