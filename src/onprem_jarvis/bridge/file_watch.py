"""Watching the Files roots on disk: the watchfiles adapter behind `FileTrees`.

Kept apart from the trees, as `gateway_transport` is from the gateway client:
`FileTrees` takes any `Watcher`, and tests pass a scripted one.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Final

import watchfiles

from onprem_jarvis.bridge.file_scan import is_hidden

#: Changes closer together than this become one rescan (milliseconds).
WATCH_DEBOUNCE_MS: Final = 400


async def watch_roots(roots: Sequence[Path], stop: asyncio.Event) -> AsyncIterator[set[str]]:
    """Yield the roots with a visible change, batch by batch, until `stop` is set.

    Uses inotify through watchfiles; changes inside hidden parts (`.git`,
    `node_modules`, ...) are filtered out before they cost a rescan.

    `watch_filter` only filters events, while watchfiles walks every directory
    to add a watch — hidden ones included. A folder this process cannot read
    is therefore skipped rather than fatal: the bridge runs as its own uid, so
    a mode-0700 folder belonging to the host user is normal, and without this
    the walk raised `PermissionError` and the Files tab stopped updating with
    nothing in the log to say so.
    """

    def root_of(path: str) -> str | None:
        return next((str(root) for root in roots if Path(path).is_relative_to(root)), None)

    def visible(_: watchfiles.Change, path: str) -> bool:
        root = root_of(path)
        return root is not None and not is_hidden(str(Path(path).relative_to(root)))

    existing = [root for root in roots if root.is_dir()]
    async for changes in watchfiles.awatch(
        *existing,
        watch_filter=visible,
        stop_event=stop,
        debounce=WATCH_DEBOUNCE_MS,
        ignore_permission_denied=True,
    ):
        yield {root for _, path in changes if (root := root_of(path)) is not None}
