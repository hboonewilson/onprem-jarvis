"""The OpenClaw gateway client — the only module that knows OpenClaw's API shape.

Runs are keyed by the `idempotencyKey` sent with `chat.send`, which the gateway
uses as the `runId`. `chat` and `agent` events are routed to their run; a gap in
the per-connection frame `seq` means events were lost, so active runs are
reconciled from `chat.history`. See `docs/design/design-bridge-gateway-protocol.md`.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Callable, Mapping
from typing import Any, Final

from onprem_jarvis.bridge.agent import AgentEvent, is_terminal
from onprem_jarvis.bridge.exceptions import GatewayConnectionError, GatewayError
from onprem_jarvis.bridge.gateway_connection import GatewayConnection, GatewayConnector, handshake
from onprem_jarvis.bridge.gateway_frames import EventFrame, HelloOk
from onprem_jarvis.bridge.gateway_runs import RunStream
from onprem_jarvis.core.exceptions import OperationTimeoutError
from onprem_jarvis.core.observability import get_logger, log_fields, traced

logger = get_logger(__name__)

REQUEST_TIMEOUT_S: Final = 15.0
#: Agent runs with tools can be silent for minutes; this only catches a dead run.
RUN_IDLE_TIMEOUT_S: Final = 600.0
HISTORY_RELOAD_LIMIT: Final = 20

_RunItem = AgentEvent | GatewayError


class _Run:
    """A run in flight: its ordering state and the queue its consumer reads."""

    def __init__(self, run_id: str, session_key: str, text: str) -> None:
        self.stream = RunStream(run_id, sent=text)
        self.session_key = session_key
        self.queue: asyncio.Queue[_RunItem] = asyncio.Queue()

    def put(self, events: list[AgentEvent]) -> None:
        for event in events:
            self.queue.put_nowait(event)


class GatewayClient:
    """Talks to the OpenClaw gateway as a trusted local backend.

    Connects lazily and reconnects on the next call after a drop.

    Args:
        connector: Opens a transport to a URL.
        url: Gateway WebSocket URL.
        token: Shared gateway token; never logged.
        version: Client version reported in `connect`.
        request_timeout_s: Budget for one RPC response, and for the handshake.
        run_idle_timeout_s: Longest silence tolerated within one run.
        new_id: Generates request ids and idempotency keys.
    """

    def __init__(
        self,
        connector: GatewayConnector,
        *,
        url: str,
        token: str,
        version: str,
        request_timeout_s: float = REQUEST_TIMEOUT_S,
        run_idle_timeout_s: float = RUN_IDLE_TIMEOUT_S,
        new_id: Callable[[], str] = lambda: uuid.uuid4().hex,
    ) -> None:
        self._connector = connector
        self._url = url
        self._token = token
        self._version = version
        self._request_timeout_s = request_timeout_s
        self._run_idle_timeout_s = run_idle_timeout_s
        self._new_id = new_id
        self._connection: GatewayConnection | None = None
        self._runs: dict[str, _Run] = {}
        self._subscribed: set[str] = set()
        self._last_frame_seq: int | None = None
        self._background: set[asyncio.Task[None]] = set()
        self._connect_lock = asyncio.Lock()

    @traced
    async def connect(self) -> HelloOk:
        """Open the connection, handshake, assert capabilities, subscribe.

        Raises:
            GatewayConnectionError: Unreachable, or no `connect.challenge`.
            GatewayRequestError: The gateway refused `connect`.
            GatewayCapabilityError: A required method or event is missing.
        """
        transport = await self._connector(self._url)
        try:
            hello = await handshake(
                transport,
                token=self._token,
                version=self._version,
                timeout_s=self._request_timeout_s,
                request_id=self._new_id(),
            )
        except BaseException:
            await transport.close()
            raise
        self._last_frame_seq = None
        self._subscribed.clear()
        self._connection = GatewayConnection(
            transport,
            on_event=self._on_event,
            on_closed=self._on_closed,
            request_timeout_s=self._request_timeout_s,
            new_id=self._new_id,
        )
        logger.info(
            "bridge.gateway.connected",
            extra=log_fields(server_version=hello.server.version, conn_id=hello.server.conn_id),
        )
        await self._request("sessions.subscribe", {})
        return hello

    async def send(self, session_key: str, text: str) -> AsyncIterator[AgentEvent]:
        """Send a user message and stream the run's events until it ends.

        Yields:
            `ReplyDelta` and `ToolActivity` events, then exactly one terminal
            event: `ReplyFinal`, `RunAborted` or `RunFailed`.

        Raises:
            GatewayError: The connection dropped or the gateway refused the send.
            OperationTimeoutError: The run went silent for too long.
        """
        run = await self._start_run(session_key, text)
        try:
            while True:
                item = await self._next_item(run)
                if isinstance(item, GatewayError):
                    raise item
                yield item
                if is_terminal(item):
                    logger.info(
                        "bridge.gateway.run.finished",
                        extra=log_fields(run_id=run.stream.run_id, outcome=type(item).__name__),
                    )
                    return
        finally:
            self._runs.pop(run.stream.run_id, None)

    async def skills_status(self) -> Mapping[str, Any]:
        """The agent's skills, from `skills.status` (needs only `operator.read`).

        Raises:
            GatewayError: The gateway is unreachable or refused the request.
            OperationTimeoutError: It did not answer in time.
        """
        await self._ensure_connected()
        result = await self._request("skills.status", {})
        return result if isinstance(result, Mapping) else {}

    @traced
    async def abort(self, session_key: str) -> None:
        """Abort the session's active run (or whatever it is running)."""
        params: dict[str, Any] = {"sessionKey": session_key}
        run_id = next((r for r, run in self._runs.items() if run.session_key == session_key), None)
        if run_id is not None:
            params["runId"] = run_id
        result = await self._request("chat.abort", params)
        aborted = result.get("runIds", []) if isinstance(result, dict) else []
        logger.info(
            "bridge.gateway.run.aborted", extra=log_fields(run_id=run_id, runs=len(aborted))
        )

    @traced
    async def health(self) -> bool:
        """True when the gateway is reachable and reports itself healthy."""
        try:
            await self._ensure_connected()
            result = await self._request("health", {})
        except (GatewayError, OperationTimeoutError) as error:
            logger.warning(
                "bridge.gateway.health.failed", extra=log_fields(error=type(error).__name__)
            )
            return False
        return not (isinstance(result, dict) and result.get("ok") is False)

    @traced
    async def close(self) -> None:
        """Close the connection."""
        if self._connection is not None:
            await self._connection.close()
        self._connection = None

    @traced
    async def _start_run(self, session_key: str, text: str) -> _Run:
        await self._ensure_connected()
        if session_key not in self._subscribed:
            await self._request("sessions.messages.subscribe", {"key": session_key})
            self._subscribed.add(session_key)
        run_id = self._new_id()
        # Registered before sending: events can arrive ahead of the response.
        run = self._runs[run_id] = _Run(run_id, session_key, text)
        params = {"sessionKey": session_key, "message": text, "idempotencyKey": run_id}
        try:
            await self._request("chat.send", params)
        except BaseException:
            self._runs.pop(run_id, None)
            raise
        logger.info("bridge.gateway.run.started", extra=log_fields(run_id=run_id, chars=len(text)))
        return run

    async def _next_item(self, run: _Run) -> _RunItem:
        try:
            return await asyncio.wait_for(run.queue.get(), self._run_idle_timeout_s)
        except TimeoutError as error:
            raise OperationTimeoutError(
                f"Gateway run {run.stream.run_id} sent no events for {self._run_idle_timeout_s}s. "
                f"Check the agent on the gateway; the turn can be aborted and retried."
            ) from error

    async def _ensure_connected(self) -> None:
        async with self._connect_lock:
            if self._connection is None:
                await self.connect()

    async def _request(self, method: str, params: dict[str, Any]) -> Any:
        if self._connection is None:
            raise GatewayConnectionError(f"Not connected to the gateway; cannot call '{method}'.")
        return await self._connection.request(method, params)

    def _on_event(self, frame: EventFrame) -> None:
        self._check_gap(frame.seq)
        payload = frame.payload if isinstance(frame.payload, dict) else {}
        run = self._runs.get(str(payload.get("runId")))
        if run is None:
            return
        if frame.event == "chat":
            run.put(run.stream.on_chat(payload))
        elif frame.event == "agent":
            run.put(run.stream.on_agent(payload))

    def _on_closed(self, error: GatewayConnectionError) -> None:
        logger.warning("bridge.gateway.disconnected", extra=log_fields(runs=len(self._runs)))
        self._connection = None
        for run in self._runs.values():
            run.queue.put_nowait(error)

    def _check_gap(self, seq: int | None) -> None:
        if seq is None:
            return
        last, self._last_frame_seq = self._last_frame_seq, seq
        if last is None or seq <= last + 1 or not self._runs:
            return
        logger.warning("bridge.gateway.frames.gap", extra=log_fields(expected=last + 1, got=seq))
        task = asyncio.create_task(self._reconcile(list(self._runs.values())))
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def _reconcile(self, runs: list[_Run]) -> None:
        for run in runs:
            params = {"sessionKey": run.session_key, "limit": HISTORY_RELOAD_LIMIT}
            try:
                history = await self._request("chat.history", params)
            except (GatewayError, OperationTimeoutError) as error:
                logger.warning(
                    "bridge.gateway.history.failed", extra=log_fields(error=type(error).__name__)
                )
                continue
            run.put(run.stream.on_history(history if isinstance(history, dict) else {}))
