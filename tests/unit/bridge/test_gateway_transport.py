"""Tests for the websockets adapter behind the gateway transport protocol."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from websockets.exceptions import ConnectionClosedError, InvalidURI

from onprem_jarvis.bridge import gateway_transport
from onprem_jarvis.bridge.exceptions import GatewayConnectionError
from onprem_jarvis.bridge.gateway_transport import connect_websocket


class FakeWebSocket:
    def __init__(self, inbound: list[str | bytes]) -> None:
        self.inbound = inbound
        self.sent: list[str] = []
        self.closed = False

    async def send(self, frame: str) -> None:
        if self.closed:
            raise ConnectionClosedError(None, None)
        self.sent.append(frame)

    async def recv(self) -> str | bytes:
        if not self.inbound:
            raise ConnectionClosedError(None, None)
        return self.inbound.pop(0)

    async def close(self) -> None:
        self.closed = True


def patch_connect(monkeypatch: pytest.MonkeyPatch, result: Any) -> dict[str, Any]:
    seen: dict[str, Any] = {}

    async def fake_connect(url: str, **kwargs: Any) -> Any:
        seen.update(url=url, **kwargs)
        if isinstance(result, BaseException):
            raise result
        return result

    monkeypatch.setattr(gateway_transport, "_ws_connect", fake_connect)
    return seen


def test_connect_websocket_sends_and_receives_text(monkeypatch: pytest.MonkeyPatch) -> None:
    socket = FakeWebSocket(["one", b"two"])
    seen = patch_connect(monkeypatch, socket)

    async def scenario() -> list[str]:
        transport = await connect_websocket("ws://127.0.0.1:18789")
        await transport.send("hello")
        received = [await transport.recv(), await transport.recv()]
        await transport.close()
        return received

    assert asyncio.run(scenario()) == ["one", "two"]
    assert socket.sent == ["hello"]
    assert socket.closed
    assert seen["url"] == "ws://127.0.0.1:18789"
    assert seen["origin"] is None


def test_recv_after_close_raises_connection_error(monkeypatch: pytest.MonkeyPatch) -> None:
    patch_connect(monkeypatch, FakeWebSocket([]))

    async def scenario() -> None:
        transport = await connect_websocket("ws://gw")
        await transport.recv()

    with pytest.raises(GatewayConnectionError, match="closed"):
        asyncio.run(scenario())


def test_send_after_close_raises_connection_error(monkeypatch: pytest.MonkeyPatch) -> None:
    socket = FakeWebSocket([])
    socket.closed = True
    patch_connect(monkeypatch, socket)

    async def scenario() -> None:
        transport = await connect_websocket("ws://gw")
        await transport.send("x")

    with pytest.raises(GatewayConnectionError, match="closed"):
        asyncio.run(scenario())


@pytest.mark.parametrize(
    "error", [OSError("refused"), TimeoutError(), InvalidURI("bad", "not a uri")]
)
def test_connect_failure_raises_connection_error_naming_url(
    monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    patch_connect(monkeypatch, error)

    with pytest.raises(GatewayConnectionError, match="ws://gw:1"):
        asyncio.run(connect_websocket("ws://gw:1"))


def test_recv_undecodable_binary_frame_raises_connection_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_connect(monkeypatch, FakeWebSocket([b"\xff\xfe"]))

    async def scenario() -> None:
        transport = await connect_websocket("ws://gw")
        await transport.recv()

    with pytest.raises(GatewayConnectionError, match="UTF-8"):
        asyncio.run(scenario())
