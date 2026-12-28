"""Keeping one page told the bridge is alive and whether it can take a turn.

After `hello` a page hears a `heartbeat` every few seconds, so a dead socket
shows itself; and a page told `ready: false` is sent `hello.ack` again as soon
as the agent can serve, so it enables input without a reload.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from typing import Final

from onprem_jarvis.bridge.exceptions import BrowserDisconnectedError
from onprem_jarvis.bridge.turn_ports import ReplyChannel
from onprem_jarvis.core.observability import get_logger, log_fields
from onprem_jarvis.protocol import Heartbeat, HelloAck, HelloAckPayload

logger = get_logger(__name__)

#: How often a session that answered `ready: false` asks again.
READY_RECHECK_S: Final = 5.0
#: How often the bridge says it is still there; the page gives up after about
#: two and a half of these without any frame (`web/core/transport.js`).
HEARTBEAT_S: Final = 10.0


class SessionLiveness:
    """The heartbeat and the readiness recheck for one browser connection.

    Args:
        channel: This browser's connection.
        ready: Reports whether a turn could be served now.
        recheck_s: After a `ready: false` answer, how often to check again.
        heartbeat_s: How often to send `heartbeat`.
    """

    def __init__(
        self,
        channel: ReplyChannel,
        ready: Callable[[], Awaitable[bool]],
        *,
        recheck_s: float = READY_RECHECK_S,
        heartbeat_s: float = HEARTBEAT_S,
    ) -> None:
        self._channel = channel
        self._ready = ready
        self._recheck_s = recheck_s
        self._heartbeat_s = heartbeat_s
        self._recheck: asyncio.Task[None] | None = None
        self._beating: asyncio.Task[None] | None = None

    async def check(self) -> bool:
        """Whether a turn could be served now, ending any recheck in progress."""
        await self._stop_recheck()
        return await self._ready()

    def follow(self, ready: bool) -> None:
        """After `hello.ack`: start the heartbeat once, and recheck if not `ready`."""
        if self._beating is None:
            self._beating = asyncio.create_task(self._beat())
        if not ready:
            self._recheck = asyncio.create_task(self._announce_when_ready())

    async def close(self) -> None:
        """Stop both, waiting for them to end."""
        await self._stop_recheck()
        task, self._beating = self._beating, None
        await _stop(task)

    async def _announce_when_ready(self) -> None:
        checks = 0
        while True:
            await asyncio.sleep(self._recheck_s)
            checks += 1
            if await self._ready():
                break
        logger.info("bridge.session.ready.recovered", extra=log_fields(checks=checks))
        await self._channel.send(HelloAck(payload=HelloAckPayload(ready=True)))

    async def _beat(self) -> None:
        while True:
            await asyncio.sleep(self._heartbeat_s)
            try:
                await self._channel.send(Heartbeat())
            except BrowserDisconnectedError:
                return

    async def _stop_recheck(self) -> None:
        task, self._recheck = self._recheck, None
        await _stop(task)


async def _stop(task: asyncio.Task[None] | None) -> None:
    """Cancel a background task and wait for it to end."""
    if task is not None:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
