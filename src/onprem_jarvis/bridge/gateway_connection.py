"""One handshaken gateway connection: RPC by request id, events to a callback.

`GatewayClient` builds on this; it owns runs and sessions, this owns frames.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from onprem_jarvis.bridge.exceptions import (
    GatewayConnectionError,
    GatewayError,
    GatewayRequestError,
)
from onprem_jarvis.bridge.gateway_frames import (
    EventFrame,
    HelloOk,
    ResponseFrame,
    connect_params,
    parse_frame,
    parse_hello_ok,
    request_frame,
)
from onprem_jarvis.core.exceptions import OperationTimeoutError
from onprem_jarvis.core.observability import get_logger, log_fields

logger = get_logger(__name__)


class GatewayTransport(Protocol):
    """One open gateway connection carrying text frames."""

    async def send(self, frame: str) -> None:
        """Send one frame."""

    async def recv(self) -> str:
        """Receive one frame; raise `GatewayConnectionError` once closed."""

    async def close(self) -> None:
        """Close the connection."""


GatewayConnector = Callable[[str], Awaitable[GatewayTransport]]


async def handshake(
    transport: GatewayTransport,
    *,
    token: str,
    version: str,
    timeout_s: float,
    request_id: str,
) -> HelloOk:
    """Wait for `connect.challenge`, send `connect`, and validate `hello-ok`.

    The whole exchange shares one `timeout_s` budget: a gateway that sends the
    challenge and then never answers would otherwise hang the caller, which at
    runtime holds the client's connect lock.

    Raises:
        GatewayConnectionError: The handshake did not finish within `timeout_s`.
        GatewayRequestError: The gateway refused `connect`.
        GatewayCapabilityError: A required method or event is missing.
    """
    stage = "connect.challenge"
    try:
        async with asyncio.timeout(timeout_s):
            while not _is_event(parse_frame(await transport.recv()), "connect.challenge"):
                pass
            stage = "connect response"
            params = connect_params(token=token, version=version)
            await transport.send(request_frame(request_id, "connect", params))
            while True:
                frame = parse_frame(await transport.recv())
                if isinstance(frame, ResponseFrame) and frame.id == request_id:
                    return parse_hello_ok(payload_or_raise("connect", frame))
    except TimeoutError as error:
        raise GatewayConnectionError(
            f"Gateway sent no {stage} within {timeout_s}s. "
            f"Is OPENCLAW_GATEWAY_URL an OpenClaw gateway speaking protocol 4, and is it "
            f"still starting up?"
        ) from error


class GatewayConnection:
    """Multiplexes RPCs and events over one handshaken transport.

    Args:
        transport: An open transport that has completed `handshake`.
        on_event: Called for every event frame, in arrival order.
        on_closed: Called once when the transport closes.
        request_timeout_s: Budget for one RPC response.
        new_id: Generates request ids.
    """

    def __init__(
        self,
        transport: GatewayTransport,
        *,
        on_event: Callable[[EventFrame], None],
        on_closed: Callable[[GatewayConnectionError], None],
        request_timeout_s: float,
        new_id: Callable[[], str],
    ) -> None:
        self._transport = transport
        self._on_event = on_event
        self._on_closed = on_closed
        self._request_timeout_s = request_timeout_s
        self._new_id = new_id
        self._pending: dict[str, asyncio.Future[ResponseFrame]] = {}
        self._reader = asyncio.create_task(self._read_loop())

    async def request(self, method: str, params: dict[str, Any]) -> Any:
        """Call `method` and return its response payload.

        Raises:
            GatewayRequestError: The gateway answered `ok: false`.
            GatewayConnectionError: The connection closed first.
            OperationTimeoutError: No answer within the request budget.
        """
        request_id = self._new_id()
        future = self._pending[request_id] = asyncio.get_running_loop().create_future()
        try:
            await self._transport.send(request_frame(request_id, method, params))
            frame = await asyncio.wait_for(future, self._request_timeout_s)
        except TimeoutError as error:
            raise OperationTimeoutError(
                f"Gateway did not answer '{method}' within {self._request_timeout_s}s."
            ) from error
        finally:
            self._pending.pop(request_id, None)
        return payload_or_raise(method, frame)

    async def close(self) -> None:
        """Stop reading and close the transport."""
        self._reader.cancel()
        await self._transport.close()

    async def _read_loop(self) -> None:
        try:
            await self._read_frames()
        except GatewayConnectionError as error:
            self._fail(error)
        except Exception as error:
            # Anything else would end this task silently, leaving a connection
            # that looks open but never answers, and so is never replaced.
            logger.exception(
                "bridge.gateway.reader.failed", extra=log_fields(error=type(error).__name__)
            )
            await self._transport.close()
            self._fail(GatewayConnectionError(f"Gateway reader failed: {type(error).__name__}."))

    async def _read_frames(self) -> None:
        while True:
            raw = await self._transport.recv()
            try:
                frame = parse_frame(raw)
            except GatewayError as error:
                logger.warning(
                    "bridge.gateway.frame.rejected", extra=log_fields(problem=str(error))
                )
                continue
            if isinstance(frame, ResponseFrame):
                self._resolve(frame)
            elif isinstance(frame, EventFrame):
                self._on_event(frame)

    def _fail(self, error: GatewayConnectionError) -> None:
        for future in self._pending.values():
            if not future.done():
                future.set_exception(error)
        self._on_closed(error)

    def _resolve(self, frame: ResponseFrame) -> None:
        future = self._pending.get(frame.id)
        if future is not None and not future.done():
            future.set_result(frame)


def payload_or_raise(method: str, frame: ResponseFrame) -> Any:
    """Return a response's payload, or raise its error."""
    if frame.ok:
        return frame.payload
    error = frame.error
    raise GatewayRequestError(
        method,
        code=error.code if error else "UNKNOWN",
        message=error.message if error else "no error detail",
        retryable=error.retryable if error else False,
    )


def _is_event(frame: ResponseFrame | EventFrame | None, name: str) -> bool:
    return isinstance(frame, EventFrame) and frame.event == name
