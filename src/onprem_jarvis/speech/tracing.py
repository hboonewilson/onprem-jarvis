"""Plain ASGI tracing that remains active until streaming and cancellation end."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from onprem_jarvis.core.correlation import (
    CORRELATION_HEADER,
    REQUEST_HEADER,
    correlation_fields,
    incoming_request,
)
from onprem_jarvis.core.observability import get_logger, log_fields

logger = get_logger(__name__)

#: The server span each HTTP request runs in.
HTTP_SPAN: Final = "speech.http.request"


@dataclass
class _DeliveryState:
    complete: bool = False
    disconnected: bool = False


def _identified_send(send: Send, state: _DeliveryState) -> Send:
    fields = correlation_fields()

    async def correlated_send(message: Message) -> None:
        if message["type"] == "http.response.start":
            message = {
                **message,
                "headers": [
                    *message.get("headers", []),
                    (REQUEST_HEADER.encode(), fields["request_id"].encode()),
                    (CORRELATION_HEADER.encode(), fields["correlation_id"].encode()),
                ],
            }
        await send(message)
        if message["type"] == "http.response.body" and not message.get("more_body", False):
            state.complete = True

    return correlated_send


class SpeechTracing:
    """Trace an HTTP request without buffering or consuming disconnect messages."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Keep request identity across the whole response, including streaming work."""
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        with incoming_request(dict(Headers(scope=scope)), HTTP_SPAN):
            state = _DeliveryState()

            async def observed_receive() -> Message:
                message = await receive()
                state.disconnected |= message["type"] == "http.disconnect"
                return message

            outcome = "ok"
            try:
                await self._app(scope, observed_receive, _identified_send(send, state))
            except BaseException as error:
                outcome = type(error).__name__
                raise
            finally:
                if state.disconnected and not state.complete:
                    outcome = "disconnected"
                logger.info("speech.request.finished", extra=log_fields(outcome=outcome))
