"""An in-memory OpenClaw gateway for unit tests: no sockets, scripted replies.

It speaks the frame protocol the real gateway does — `connect.challenge` first,
`res` frames by request id, `event` frames with a per-connection `seq` — so the
client is exercised end to end without a network.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import Any

from onprem_jarvis.bridge.exceptions import GatewayConnectionError
from onprem_jarvis.bridge.gateway_frames import REQUIRED_EVENTS, REQUIRED_METHODS

Reply = tuple[bool, Any]
Handler = Callable[[dict[str, Any]], Reply]


def hello_ok_payload() -> dict[str, Any]:
    """A `hello-ok` advertising everything the bridge requires."""
    return {
        "type": "hello-ok",
        "protocol": 4,
        "server": {"version": "2026.8.2", "connId": "conn-1"},
        "features": {"methods": list(REQUIRED_METHODS), "events": list(REQUIRED_EVENTS)},
        "snapshot": {},
        "auth": {"role": "operator", "scopes": ["operator.read", "operator.write"]},
        "policy": {"tickIntervalMs": 30000},
    }


def chat_message(text: str) -> dict[str, Any]:
    """A cumulative assistant message snapshot, as carried by chat deltas."""
    return {"role": "assistant", "content": [{"type": "text", "text": text}]}


class FakeGatewayTransport:
    """One fake connection. Tests script it through `handlers` and `push_event`."""

    def __init__(self, *, send_challenge: bool = True) -> None:
        self.sent: list[dict[str, Any]] = []
        self.closed = False
        self.silent_methods: set[str] = set()
        self.handlers: dict[str, Handler] = {
            "connect": lambda _: (True, hello_ok_payload()),
            "sessions.subscribe": lambda _: (True, {"subscribed": True}),
            "sessions.messages.subscribe": lambda p: (True, {"subscribed": True, "key": p["key"]}),
            "chat.send": lambda p: (True, {"runId": p["idempotencyKey"], "status": "started"}),
            "chat.abort": lambda _: (True, {"ok": True, "aborted": True, "runIds": ["r"]}),
            "chat.history": lambda _: (True, {"messages": [], "inFlightRun": {"runId": "r"}}),
            "health": lambda _: (True, {"ok": True}),
        }
        self.on_request: Callable[[str, dict[str, Any]], None] | None = None
        self._inbound: asyncio.Queue[str | BaseException | None] = asyncio.Queue()
        self._seq = 0
        if send_challenge:
            self.push_event("connect.challenge", {"nonce": "n-1", "ts": 1})

    def methods(self) -> list[str]:
        """Methods requested so far, in order."""
        return [f["method"] for f in self.sent if f.get("type") == "req"]

    def params(self, method: str) -> dict[str, Any]:
        """Params of the most recent request for `method`."""
        params: dict[str, Any] = next(
            f["params"] for f in reversed(self.sent) if f.get("method") == method
        )
        return params

    def push_raw(self, raw: str) -> None:
        """Deliver an arbitrary frame body."""
        self._inbound.put_nowait(raw)

    def push_event(self, event: str, payload: Any, *, skip_seq: int = 0) -> None:
        """Deliver an event frame; `skip_seq` simulates frames lost in transit."""
        self._seq += 1 + skip_seq
        self.push_raw(
            json.dumps({"type": "event", "event": event, "payload": payload, "seq": self._seq})
        )

    def push_error(self, error: BaseException) -> None:
        """Make the next `recv` raise `error`, as a buggy transport or decoder might."""
        self._inbound.put_nowait(error)

    def drop_connection(self) -> None:
        """Simulate the gateway going away."""
        self._inbound.put_nowait(None)

    async def send(self, frame: str) -> None:
        body = json.loads(frame)
        self.sent.append(body)
        method = body["method"]
        if method in self.silent_methods:
            return
        ok, payload = self.handlers[method](body.get("params", {}))
        response: dict[str, Any] = {"type": "res", "id": body["id"], "ok": ok}
        if payload is not None:
            response["payload" if ok else "error"] = payload
        self.push_raw(json.dumps(response))
        if self.on_request is not None:
            self.on_request(method, body.get("params", {}))

    async def recv(self) -> str:
        raw = await self._inbound.get()
        if raw is None:
            raise GatewayConnectionError("fake gateway connection closed")
        if isinstance(raw, BaseException):
            raise raw
        return raw

    async def close(self) -> None:
        self.closed = True
        self._inbound.put_nowait(None)


class FakeConnector:
    """Hands out fake connections and records the URLs dialled."""

    def __init__(self, *transports: FakeGatewayTransport) -> None:
        self._transports = list(transports)
        self.urls: list[str] = []

    async def __call__(self, url: str) -> FakeGatewayTransport:
        self.urls.append(url)
        if not self._transports:
            raise GatewayConnectionError(f"fake gateway refused {url}")
        return self._transports.pop(0)
