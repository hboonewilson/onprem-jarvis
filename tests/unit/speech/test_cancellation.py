"""Running blocking speech work while watching for the HTTP client to leave."""

from __future__ import annotations

import asyncio
import threading

import pytest

from onprem_jarvis.speech.cancellation import run_cancellable
from onprem_jarvis.speech.exceptions import SpeechCancelledError


def never_disconnected() -> asyncio.Future[bool]:
    future: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
    future.set_result(False)
    return future


def test_returns_the_work_result_when_the_client_stays() -> None:
    async def scenario() -> str:
        return await run_cancellable(lambda cancel: "audio", never_disconnected, poll_s=0.01)

    assert asyncio.run(scenario()) == "audio"


def test_a_disconnect_sets_cancel_and_the_work_ends_early() -> None:
    def work(cancel: threading.Event) -> str:
        if cancel.wait(timeout=5):
            raise SpeechCancelledError("stopped")
        return "finished"

    async def gone() -> bool:
        return True

    async def scenario() -> str:
        return await run_cancellable(work, gone, poll_s=0.01)

    with pytest.raises(SpeechCancelledError):
        asyncio.run(scenario())


def test_cancelling_the_request_task_also_cancels_the_work() -> None:
    seen = threading.Event()

    def work(cancel: threading.Event) -> None:
        seen.set()
        cancel.wait(timeout=5)

    async def scenario() -> bool:
        task = asyncio.ensure_future(run_cancellable(work, never_disconnected, poll_s=0.01))
        await asyncio.to_thread(seen.wait, 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return True

    assert asyncio.run(scenario())
