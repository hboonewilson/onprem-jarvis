"""The watchfiles adapter, against the real disk: inotify, hidden parts, unreadable folders."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from onprem_jarvis.bridge.file_watch import watch_roots


def test_watch_roots_reports_a_visible_change_and_ignores_hidden_ones(tmp_path: Path) -> None:
    """Against the real disk: watchfiles over inotify."""
    root = tmp_path / "root"
    (root / ".git").mkdir(parents=True)

    async def scenario() -> list[set[str]]:
        stop = asyncio.Event()
        seen: list[set[str]] = []

        async def collect() -> None:
            async for batch in watch_roots([root], stop):
                seen.append(batch)
                stop.set()

        task = asyncio.create_task(collect())
        await asyncio.sleep(0.3)
        (root / ".git" / "index").write_text("noise")
        await asyncio.sleep(0.6)
        assert seen == [], "a change under .git is not a change to the tree"
        (root / "note.md").write_text("x")
        await asyncio.wait_for(task, timeout=10)
        return seen

    assert asyncio.run(scenario()) == [{str(root)}]


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read any directory")
def test_watch_roots_keeps_watching_past_a_directory_it_cannot_read(tmp_path: Path) -> None:
    """A mode-0700 folder must not kill the watcher.

    Found on the Pi 2026-10-17: the bridge container runs as its own uid, so a
    folder owned by the host user with mode 0700 is unreadable to it.
    `watch_filter` only filters events; watchfiles still walks every directory
    to add a watch, so the walk raised PermissionError and the Files tab
    silently stopped updating.
    """
    root = tmp_path / "root"
    locked = root / "locked"
    locked.mkdir(parents=True)
    locked.chmod(0o000)

    async def scenario() -> list[set[str]]:
        stop = asyncio.Event()
        seen: list[set[str]] = []

        async def collect() -> None:
            async for batch in watch_roots([root], stop):
                seen.append(batch)
                stop.set()

        task = asyncio.create_task(collect())
        await asyncio.sleep(0.3)
        (root / "note.md").write_text("x")
        await asyncio.wait_for(task, timeout=10)
        return seen

    try:
        assert asyncio.run(scenario()) == [{str(root)}]
    finally:
        locked.chmod(0o700)
