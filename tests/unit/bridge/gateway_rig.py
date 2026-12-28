"""Shared harness for the gateway-client tests.

Every test needs a client wired to one or more fake transports and a way to
queue the frames the gateway would send back. `test_gateway_client.py` and
`test_gateway_client_recovery.py` both build on this.
"""

from __future__ import annotations

import itertools
from typing import Any

from onprem_jarvis.bridge.agent import AgentEvent
from onprem_jarvis.bridge.gateway_client import GatewayClient

from .fake_gateway import FakeConnector, FakeGatewayTransport

URL = "ws://127.0.0.1:18789"
SESSION = "agent:main:voice"


def make_client(*transports: FakeGatewayTransport, timeout_s: float = 1.0) -> GatewayClient:
    ids = itertools.count(1)
    return GatewayClient(
        FakeConnector(*transports),
        url=URL,
        token="tok-secret-value",
        version="0.1.0",
        request_timeout_s=timeout_s,
        run_idle_timeout_s=timeout_s,
        new_id=lambda: f"id-{next(ids)}",
    )


def reply_with(gateway: FakeGatewayTransport, *payloads: tuple[str, dict[str, Any]]) -> None:
    """After chat.send, stream the given (event, payload) pairs for its run."""

    def on_request(method: str, params: dict[str, Any]) -> None:
        if method == "chat.send":
            for event, payload in payloads:
                gateway.push_event(event, {"runId": params["idempotencyKey"], **payload})

    gateway.on_request = on_request


async def collect(client: GatewayClient, text: str = "hi") -> list[AgentEvent]:
    return [event async for event in client.send(SESSION, text)]
