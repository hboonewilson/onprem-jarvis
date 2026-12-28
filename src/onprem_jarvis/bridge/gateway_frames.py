"""OpenClaw gateway frames: parsing at the edge into typed objects.

Every frame is one of `req`, `res` or `event`. Parsing is tolerant — unknown
fields are ignored and unknown frame types skipped — because schema parity
across OpenClaw versions is unproven. Capability is checked from `hello-ok`,
never inferred from a version number. See `docs/design/design-bridge-gateway-protocol.md`.
"""

from __future__ import annotations

import json
import sys
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from onprem_jarvis.bridge.exceptions import GatewayCapabilityError, GatewayError

GATEWAY_PROTOCOL: Final = 4
CLIENT_ID: Final = "gateway-client"
CLIENT_MODE: Final = "backend"
#: Without `tool-events` the gateway sends no live tool events AND reports no
#: handshake error. Never remove it.
CLIENT_CAPS: Final = ("tool-events",)
SCOPES: Final = ("operator.read", "operator.write")

REQUIRED_METHODS: Final = (
    "chat.send",
    "chat.abort",
    "chat.history",
    "sessions.subscribe",
    "sessions.messages.subscribe",
    "health",
)
REQUIRED_EVENTS: Final = ("chat", "agent")


class _Tolerant(BaseModel):
    """Base for gateway shapes: ignore unknown fields, require none optional."""

    model_config = ConfigDict(extra="ignore", frozen=True, populate_by_name=True)


class ErrorShape(_Tolerant):
    """The `error` object on a failed response."""

    code: str
    message: str
    retryable: bool = False


class ResponseFrame(_Tolerant):
    """A `res` frame answering one request by `id`."""

    type: Literal["res"]
    id: str
    ok: bool
    payload: Any = None
    error: ErrorShape | None = None


class EventFrame(_Tolerant):
    """An `event` frame. `seq` counts events on this connection only."""

    type: Literal["event"]
    event: str
    payload: Any = None
    seq: int | None = None


class _ServerInfo(_Tolerant):
    version: str = "unknown"
    conn_id: str = Field(default="unknown", alias="connId")


class _Features(_Tolerant):
    methods: list[str]
    events: list[str]


class _Policy(_Tolerant):
    tick_interval_ms: int = Field(default=30_000, alias="tickIntervalMs")


class HelloOk(_Tolerant):
    """The `connect` response payload: what this gateway actually supports."""

    type: Literal["hello-ok"]
    protocol: int
    server: _ServerInfo = _ServerInfo()
    features: _Features
    policy: _Policy = _Policy()


def connect_params(*, token: str, version: str) -> dict[str, Any]:
    """Build `connect` params for a trusted local backend client.

    `gateway-client` in `backend` mode on a direct loopback connection may omit
    device identity when it authenticates with the shared token.
    """
    return {
        "minProtocol": GATEWAY_PROTOCOL,
        "maxProtocol": GATEWAY_PROTOCOL,
        "client": {
            "id": CLIENT_ID,
            "version": version,
            "platform": sys.platform,
            "mode": CLIENT_MODE,
        },
        "role": "operator",
        "scopes": list(SCOPES),
        "caps": list(CLIENT_CAPS),
        "auth": {"token": token},
    }


def request_frame(request_id: str, method: str, params: dict[str, Any]) -> str:
    """Render a `req` frame."""
    return json.dumps({"type": "req", "id": request_id, "method": method, "params": params})


def parse_frame(raw: str | bytes) -> ResponseFrame | EventFrame | None:
    """Parse one inbound frame.

    Returns:
        The typed frame, or None for a frame type this client does not know.

    Raises:
        GatewayError: The frame was not a JSON object or failed validation.
    """
    try:
        body = json.loads(raw)
    except ValueError as error:
        raise GatewayError(f"Gateway sent a frame that is not JSON: {error}") from error
    if not isinstance(body, dict):
        raise GatewayError(f"Gateway sent a {type(body).__name__} frame, expected an object.")
    kind = body.get("type")
    model: type[ResponseFrame] | type[EventFrame]
    if kind == "res":
        model = ResponseFrame
    elif kind == "event":
        model = EventFrame
    else:
        return None
    try:
        return model.model_validate(body)
    except ValidationError as error:
        raise GatewayError(
            f"Gateway '{body['type']}' frame failed validation: {error.errors()[0]['msg']} "
            f"at {'.'.join(str(p) for p in error.errors()[0]['loc'])}."
        ) from error


def parse_hello_ok(payload: Any) -> HelloOk:
    """Validate the `connect` response and assert required capabilities.

    Raises:
        GatewayError: The payload is not a `hello-ok`.
        GatewayCapabilityError: Wrong protocol, or a required method or event
            is missing. Fails loudly at startup rather than silently later.
    """
    try:
        hello = HelloOk.model_validate(payload)
    except ValidationError as error:
        raise GatewayError(
            f"Gateway connect response was not a valid hello-ok: {error.errors()[0]['msg']}."
        ) from error
    if hello.protocol != GATEWAY_PROTOCOL:
        raise GatewayCapabilityError(
            f"Gateway negotiated protocol {hello.protocol}; the bridge speaks {GATEWAY_PROTOCOL}."
        )
    missing = [m for m in REQUIRED_METHODS if m not in hello.features.methods] + [
        f"event:{e}" for e in REQUIRED_EVENTS if e not in hello.features.events
    ]
    if missing:
        raise GatewayCapabilityError(
            f"Gateway {hello.server.version} lacks {', '.join(missing)}. The bridge cannot run "
            f"against it; check the OpenClaw version and the token's scopes."
        )
    return hello
