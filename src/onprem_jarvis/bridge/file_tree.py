"""The Files roots' light trees, kept current while the bridge runs.

Each root's tree has a version that grows by one with every change seen on
disk, and the bridge keeps the recent deltas (JSON Patch, RFC 6902), so a
browser that reconnects gets only what it missed. A new bridge run starts a
new `epoch`, so an old run's version 3 is never mistaken for this one's
(docs/plans/completed/plan-context-tray.md, "Sync").

Content edits change nothing here: the tree holds names and kinds only, so
only adds, removes and renames become deltas.
"""

from __future__ import annotations

import asyncio
import secrets
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import jsonpatch

from onprem_jarvis.bridge.exceptions import BrowserDisconnectedError
from onprem_jarvis.bridge.file_scan import Kind, scan, tree_hash
from onprem_jarvis.core.observability import get_logger, log_fields, traced
from onprem_jarvis.protocol import PatchOp

logger = get_logger(__name__)

#: Deltas kept per root for browsers catching up; older ones get a snapshot.
DELTA_HISTORY: Final = 64

Scanner = Callable[[Path], dict[str, Kind]]
Watcher = Callable[[Sequence[Path], asyncio.Event], AsyncIterator[set[str]]]


@dataclass(frozen=True)
class TreeDelta:
    """How a tree changed from version `base` to `version`, ending at `hash`."""

    base: int
    version: int
    hash: str
    patch: list[PatchOp]


Follower = Callable[[str, TreeDelta], Awaitable[None]]


class FileTree:
    """One root's tree, its version, and the deltas that led to it."""

    def __init__(self, root: Path, epoch: str, scanner: Scanner = scan) -> None:
        self.root = root
        self.epoch = epoch
        self._scan = scanner
        self.entries: Mapping[str, Kind] = scanner(root)
        self.version = 0
        self.hash = tree_hash(self.entries)
        self._deltas: deque[TreeDelta] = deque(maxlen=DELTA_HISTORY)

    def rescan(self) -> TreeDelta | None:
        """Read the root again; the delta if anything changed, else `None`."""
        entries = self._scan(self.root)
        ops = jsonpatch.make_patch(dict(self.entries), entries).patch
        if not ops:
            return None
        delta = TreeDelta(
            base=self.version,
            version=self.version + 1,
            hash=tree_hash(entries),
            patch=[PatchOp.model_validate(op) for op in ops],
        )
        self.entries, self.version, self.hash = entries, delta.version, delta.hash
        self._deltas.append(delta)
        return delta

    def since(self, epoch: str | None, version: int | None) -> list[TreeDelta] | None:
        """The deltas from `version` to now, or `None` when only a snapshot will do."""
        if epoch != self.epoch or version is None or version > self.version:
            return None
        if version == self.version:
            return []
        deltas = [delta for delta in self._deltas if delta.base >= version]
        if not deltas or deltas[0].base != version:
            return None
        return deltas


class FileTrees:
    """Every Files root's tree, shared by all browser connections.

    Args:
        roots: The configured roots, in the order the browser offers them.
        epoch: This bridge run; random by default.
        scanner: Reads one root's tree.
        watch: Yields the roots that changed on disk, batch by batch;
            `None` never refreshes.
    """

    def __init__(
        self,
        roots: Sequence[Path],
        *,
        epoch: str | None = None,
        scanner: Scanner = scan,
        watch: Watcher | None = None,
    ) -> None:
        self.epoch = epoch or secrets.token_hex(8)
        self._trees = {str(root): FileTree(root, self.epoch, scanner) for root in roots}
        self._followers: dict[str, list[Follower]] = {root: [] for root in self._trees}
        self._watch = watch
        entries = sum(len(tree.entries) for tree in self._trees.values())
        logger.info("bridge.files.scanned", extra=log_fields(roots=len(roots), entries=entries))

    @property
    def roots(self) -> list[str]:
        """The roots a browser may pick, the default first."""
        return list(self._trees)

    def tree(self, root: str | None) -> FileTree | None:
        """The tree of `root`, or of the default root when `None`."""
        if root is None:
            return next(iter(self._trees.values()), None)
        return self._trees.get(root)

    def follow(self, root: str, follower: Follower) -> None:
        """Send `root`'s future deltas to `follower`."""
        self._followers[root].append(follower)

    def unfollow(self, root: str, follower: Follower) -> None:
        """Stop sending `root`'s deltas to `follower`."""
        if follower in self._followers.get(root, []):
            self._followers[root].remove(follower)

    async def run(self, stop: asyncio.Event) -> None:
        """Rescan each root the watcher reports changed, until `stop` is set."""
        if self._watch is None or not self._trees:
            return
        roots = [tree.root for tree in self._trees.values()]
        async for changed in self._watch(roots, stop):
            for root in sorted(changed & self._trees.keys()):
                await self.refresh(root)

    @traced
    async def refresh(self, root: str) -> None:
        """Rescan `root` off the event loop and send any delta to its followers."""
        delta = await asyncio.to_thread(self._trees[root].rescan)
        if delta is None:
            return
        logger.info("bridge.files.changed", extra=log_fields(version=delta.version))
        for follower in list(self._followers[root]):
            try:
                await follower(root, delta)
            except BrowserDisconnectedError as error:
                logger.info(
                    "bridge.files.follower.dropped", extra=log_fields(error=type(error).__name__)
                )
                self.unfollow(root, follower)
            except Exception as error:  # a broken follower must not stop the others
                logger.exception(
                    "bridge.files.follower.failed", extra=log_fields(error=type(error).__name__)
                )
                self.unfollow(root, follower)

    def resolve(self, paths: Sequence[str]) -> list[str]:
        """The paths a root's tree lists, in order, once each.

        A file is its path; a folder is its path with a trailing `/`, which
        tells the agent it is a place. Anything else (outside every root,
        the wrong kind, gone, `..` tricks) is dropped: only what the Files tab
        shows may go to the agent.
        """
        return [path for path in dict.fromkeys(paths) if self._is_listed(path)]

    def _is_listed(self, path: str) -> bool:
        kind: Kind = "dir" if path.endswith("/") else "file"
        for root, tree in self._trees.items():
            prefix = root.rstrip("/") + "/"
            relative = path[len(prefix) :].removesuffix("/")
            if path.startswith(prefix) and relative and tree.entries.get(relative) == kind:
                return True
        return False
