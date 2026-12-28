"""One browser connection's view of a Files root: answer `files.sync`, then
push that root's deltas until the browser picks another root or leaves.

File-tree messages skip the channel's redaction (`send_unredacted`): they
carry only names from the roots the user approved, never agent text, and a
redacted name would make the browser's hash check fail on every delta
(docs/plans/completed/plan-context-tray.md).
"""

from __future__ import annotations

from typing import Protocol

from onprem_jarvis.bridge.file_tree import FileTree, FileTrees, TreeDelta
from onprem_jarvis.core.observability import get_logger, log_fields
from onprem_jarvis.protocol import (
    Error,
    ErrorCode,
    ErrorPayload,
    FilesDelta,
    FilesDeltaPayload,
    FilesSnapshot,
    FilesSnapshotPayload,
    FilesSyncPayload,
    Message,
)

logger = get_logger(__name__)

UNKNOWN_ROOT = ErrorPayload(
    code=ErrorCode.FILES_UNAVAILABLE,
    message="That folder is not shared with the Files tab.",
    retryable=False,
)


class FileChannel(Protocol):
    """The slice of `BrowserChannel` file sync needs."""

    async def send(self, message: Message) -> None:
        """Send one control message, redacted."""

    async def send_unredacted(self, message: Message) -> None:
        """Send one control message as it is."""


class FilesFollower:
    """Keeps one browser's copy of one Files root current.

    Args:
        trees: The shared trees.
        channel: The browser connection.
    """

    def __init__(self, trees: FileTrees, channel: FileChannel) -> None:
        self._trees = trees
        self._channel = channel
        self._root: str | None = None

    async def sync(self, request: FilesSyncPayload) -> None:
        """Answer `files.sync`: the missed deltas, or a snapshot, then follow the root."""
        tree = self._trees.tree(request.root)
        if tree is None:
            logger.warning("bridge.files.sync.refused")
            await self._channel.send(Error(payload=UNKNOWN_ROOT))
            return
        self._follow(str(tree.root))
        deltas = tree.since(request.epoch, request.version)
        if deltas is None:
            await self._channel.send_unredacted(self._snapshot(tree))
        for delta in deltas or []:
            await self._push(str(tree.root), delta)
        logger.info("bridge.files.synced", extra=log_fields(snapshot=deltas is None))

    def close(self) -> None:
        """Stop following; the browser has gone."""
        if self._root is not None:
            self._trees.unfollow(self._root, self._push)
            self._root = None

    def _follow(self, root: str) -> None:
        if root != self._root:
            self.close()
            self._trees.follow(root, self._push)
            self._root = root

    def _snapshot(self, tree: FileTree) -> FilesSnapshot:
        payload = FilesSnapshotPayload(
            root=str(tree.root),
            roots=self._trees.roots,
            epoch=tree.epoch,
            version=tree.version,
            hash=tree.hash,
            entries=dict(tree.entries),
        )
        return FilesSnapshot(payload=payload)

    async def _push(self, root: str, delta: TreeDelta) -> None:
        payload = FilesDeltaPayload(
            root=root,
            epoch=self._trees.epoch,
            base=delta.base,
            version=delta.version,
            hash=delta.hash,
            patch=delta.patch,
        )
        await self._channel.send_unredacted(FilesDelta(payload=payload))
