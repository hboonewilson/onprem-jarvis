"""Run blocking speech work in a thread while watching for the client to leave.

When the bridge abandons a turn it closes its HTTP connection. Setting the
work's cancel event then lets the resident worker stop between synthesis units
instead of rendering audio nobody will hear.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Awaitable, Callable
from typing import Final, TypeVar

from onprem_jarvis.core.observability import get_logger

logger = get_logger(__name__)

T = TypeVar("T")

#: How often the client connection is checked while work runs.
POLL_S: Final = 0.25


async def run_cancellable(
    work: Callable[[threading.Event], T],
    is_disconnected: Callable[[], Awaitable[bool]],
    *,
    poll_s: float = POLL_S,
) -> T:
    """Run `work(cancel)` in a thread; set `cancel` if the client disconnects.

    Args:
        work: Blocking work that may watch its cancel event.
        is_disconnected: Reports whether the HTTP client has gone.
        poll_s: How often to ask.

    Returns:
        Whatever `work` returns; its exceptions propagate.
    """
    cancel = threading.Event()
    task = asyncio.ensure_future(asyncio.to_thread(work, cancel))
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=poll_s)
            if not task.done() and await is_disconnected():
                logger.info("speech.client.disconnected")
                cancel.set()
                break
        return await task
    except asyncio.CancelledError:
        cancel.set()
        raise
