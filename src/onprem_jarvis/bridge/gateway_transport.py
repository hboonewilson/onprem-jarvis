"""The real gateway transport: a thin adapter over `websockets`.

Kept tiny on purpose; all protocol logic lives above it and is tested against
an in-memory transport. No `Origin` header is sent: the gateway treats
browser-origin connections differently, and the bridge is a backend client.
"""

from __future__ import annotations

from typing import Final

from websockets.asyncio.client import ClientConnection
from websockets.asyncio.client import connect as _ws_connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI

from onprem_jarvis.bridge.exceptions import GatewayConnectionError
from onprem_jarvis.core.observability import get_logger, log_fields, traced

logger = get_logger(__name__)

#: `chat.history` replies can be large; the gateway's own cap is advertised in
#: `hello-ok.policy.maxPayload`.
MAX_FRAME_BYTES: Final = 25 * 1024 * 1024
OPEN_TIMEOUT_S: Final = 10.0


class WebsocketsTransport:
    """`GatewayTransport` over one `websockets` client connection.

    Args:
        connection: An open client connection.
    """

    def __init__(self, connection: ClientConnection) -> None:
        self._connection = connection

    async def send(self, frame: str) -> None:
        """Send one text frame.

        Raises:
            GatewayConnectionError: The connection is closed.
        """
        try:
            await self._connection.send(frame)
        except ConnectionClosed as error:
            raise GatewayConnectionError(
                f"Gateway connection closed while sending: {error}"
            ) from error

    async def recv(self) -> str:
        """Receive one frame as text.

        Raises:
            GatewayConnectionError: The connection is closed, or sent a binary
                frame that is not UTF-8 text.
        """
        try:
            message = await self._connection.recv()
        except ConnectionClosed as error:
            raise GatewayConnectionError(f"Gateway connection closed: {error}") from error
        if isinstance(message, str):
            return message
        try:
            return message.decode("utf-8")
        except UnicodeDecodeError as error:
            raise GatewayConnectionError(
                f"Gateway sent a {len(message)}-byte binary frame that is not UTF-8 text; "
                f"the gateway protocol is JSON text only."
            ) from error

    async def close(self) -> None:
        """Close the connection."""
        await self._connection.close()


@traced
async def connect_websocket(url: str) -> WebsocketsTransport:
    """Open a gateway WebSocket. Matches `GatewayConnector`.

    Raises:
        GatewayConnectionError: The gateway is unreachable or refused the upgrade.
    """
    try:
        connection = await _ws_connect(
            url, origin=None, max_size=MAX_FRAME_BYTES, open_timeout=OPEN_TIMEOUT_S
        )
    except (OSError, TimeoutError, InvalidURI, InvalidHandshake) as error:
        raise GatewayConnectionError(
            f"Could not open the gateway WebSocket at {url} ({type(error).__name__}). "
            f"Is the OpenClaw gateway running, and is OPENCLAW_GATEWAY_URL right?"
        ) from error
    logger.info("bridge.gateway.socket.opened", extra=log_fields(url=url))
    return WebsocketsTransport(connection)
