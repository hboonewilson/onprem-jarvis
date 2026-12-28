"""A Files root's tree over time: versions, deltas, and what a browser needs.

The bridge keeps recent deltas so a browser that reconnects gets only what it
missed; anything else, a different bridge run or a version too old, gets a
snapshot (docs/plans/completed/plan-context-tray.md, "Sync").
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

import jsonpatch
import pytest

from onprem_jarvis.bridge.exceptions import BrowserDisconnectedError
from onprem_jarvis.bridge.file_scan import Kind, tree_hash
from onprem_jarvis.bridge.file_tree import DELTA_HISTORY, FileTree, FileTrees, TreeDelta


class Disk:
    """A scanner whose answer the test sets."""

    def __init__(self, **roots: dict[str, Kind]) -> None:
        self.trees = {f"/{name}": entries for name, entries in roots.items()}

    def __call__(self, root: Path) -> dict[str, Kind]:
        return dict(self.trees[str(root)])


def test_a_new_tree_is_version_zero_with_its_hash() -> None:
    tree = FileTree(Path("/r"), "e1", Disk(r={"a.md": "file"}))

    assert (tree.version, tree.entries, tree.hash) == (
        0,
        {"a.md": "file"},
        tree_hash({"a.md": "file"}),
    )


def test_rescan_with_no_change_keeps_the_version() -> None:
    tree = FileTree(Path("/r"), "e1", Disk(r={"a.md": "file"}))

    assert tree.rescan() is None
    assert tree.version == 0


def test_rescan_after_a_change_is_one_delta_that_takes_the_old_tree_to_the_new() -> None:
    disk = Disk(r={"a.md": "file", "notes": "dir"})
    tree = FileTree(Path("/r"), "e1", disk)
    disk.trees["/r"] = {"b.md": "file", "notes": "dir", "notes/x.md": "file"}

    delta = tree.rescan()

    assert delta is not None
    assert (delta.base, delta.version, delta.hash) == (0, 1, tree_hash(disk.trees["/r"]))
    patch = [op.model_dump(by_alias=True, exclude_none=True) for op in delta.patch]
    assert jsonpatch.apply_patch({"a.md": "file", "notes": "dir"}, patch) == disk.trees["/r"]
    assert tree.version == 1


def change(disk: Disk, tree: FileTree, times: int) -> None:
    for i in range(times):
        disk.trees["/r"] = {f"f{tree.version + 1}-{i}.md": "file"}
        tree.rescan()


def test_since_the_current_version_is_nothing_to_send() -> None:
    tree = FileTree(Path("/r"), "e1", Disk(r={}))

    assert tree.since("e1", 0) == []


def test_since_an_older_version_is_the_deltas_in_order() -> None:
    disk = Disk(r={})
    tree = FileTree(Path("/r"), "e1", disk)
    change(disk, tree, 3)

    deltas = tree.since("e1", 1)

    assert deltas is not None
    assert [(d.base, d.version) for d in deltas] == [(1, 2), (2, 3)]


def test_since_needs_a_snapshot_for_another_run_a_future_or_a_forgotten_version() -> None:
    disk = Disk(r={})
    tree = FileTree(Path("/r"), "e1", disk)
    change(disk, tree, DELTA_HISTORY + 2)

    assert tree.since("e0", 1) is None, "another bridge run"
    assert tree.since("e1", tree.version + 1) is None, "from the future"
    assert tree.since("e1", 0) is None, "older than the kept deltas"
    assert tree.since("e1", None) is None, "no version at all"
    assert tree.since(None, 0) is None


class Watch:
    """A watcher the test feeds with batches of changed roots."""

    def __init__(self) -> None:
        self.batches: asyncio.Queue[set[str]] = asyncio.Queue()

    async def __call__(self, roots: Sequence[Path], stop: asyncio.Event) -> AsyncIterator[set[str]]:
        while not stop.is_set():
            yield await self.batches.get()


def trees_for(disk: Disk, watch: Watch | None = None) -> FileTrees:
    return FileTrees([Path("/a"), Path("/b")], epoch="e1", scanner=disk, watch=watch or Watch())


def test_roots_are_listed_in_order_and_the_first_is_the_default() -> None:
    trees = trees_for(Disk(a={}, b={}))

    assert trees.roots == ["/a", "/b"]
    assert trees.tree(None) is trees.tree("/a")
    assert trees.tree("/nope") is None


def test_a_change_on_disk_reaches_every_follower_of_that_root() -> None:
    disk = Disk(a={}, b={})
    watch = Watch()
    trees = trees_for(disk, watch)
    got: list[tuple[str, TreeDelta]] = []

    async def scenario() -> None:
        async def follower(root: str, delta: TreeDelta) -> None:
            got.append((root, delta))

        trees.follow("/a", follower)
        stop = asyncio.Event()
        running = asyncio.create_task(trees.run(stop))
        disk.trees["/a"] = {"new.md": "file"}
        await watch.batches.put({"/a", "/b"})
        while not got:
            await asyncio.sleep(0)
        stop.set()
        await watch.batches.put(set())
        await running

    asyncio.run(scenario())

    assert [(root, d.version) for root, d in got] == [("/a", 1)]


@pytest.mark.parametrize(
    ("failure", "event", "level"),
    [
        (BrowserDisconnectedError("gone"), "bridge.files.follower.dropped", logging.INFO),
        (RuntimeError("a bug"), "bridge.files.follower.failed", logging.ERROR),
    ],
)
def test_a_follower_that_fails_is_dropped_and_the_others_still_hear(
    failure: Exception, event: str, level: int, logs: pytest.LogCaptureFixture
) -> None:
    disk = Disk(a={}, b={})
    trees = trees_for(disk)
    heard: list[int] = []

    async def scenario() -> None:
        async def broken(root: str, delta: TreeDelta) -> None:
            raise failure

        async def fine(root: str, delta: TreeDelta) -> None:
            heard.append(delta.version)

        trees.follow("/a", broken)
        trees.follow("/a", fine)
        for version in (1, 2):
            disk.trees["/a"] = {f"v{version}.md": "file"}
            await trees.refresh("/a")

    asyncio.run(scenario())

    assert heard == [1, 2]
    [record] = [r for r in logs.records if r.getMessage() == event]
    assert record.levelno == level


def test_unfollow_stops_the_deltas() -> None:
    disk = Disk(a={}, b={})
    trees = trees_for(disk)
    heard: list[int] = []

    async def follower(root: str, delta: TreeDelta) -> None:
        heard.append(delta.version)

    async def scenario() -> None:
        trees.follow("/a", follower)
        trees.unfollow("/a", follower)
        disk.trees["/a"] = {"x.md": "file"}
        await trees.refresh("/a")

    asyncio.run(scenario())

    assert heard == []


def test_resolve_keeps_files_under_a_root_and_in_its_tree_once_each() -> None:
    trees = trees_for(Disk(a={"notes": "dir", "notes/x.md": "file"}, b={"y.md": "file"}))

    kept = trees.resolve(
        [
            "/a/notes/x.md",
            "/b/y.md",
            "/a/notes",
            "/a/missing.md",
            "/c/z.md",
            "/a/../b/y.md",
            "/b/y.md",
        ]
    )

    assert kept == ["/a/notes/x.md", "/b/y.md"]


def test_run_without_a_watcher_returns_at_once() -> None:
    trees = FileTrees([Path("/a")], scanner=Disk(a={}), watch=None)

    asyncio.run(trees.run(asyncio.Event()))


def test_resolve_keeps_folders_written_with_a_trailing_slash() -> None:
    """A folder points the agent at a place; the slash says it is one."""
    trees = trees_for(Disk(a={"notes": "dir", "notes/x.md": "file"}, b={}))

    kept = trees.resolve(["/a/notes/", "/a/notes/x.md/", "/a/missing/", "/a/notes"])

    assert kept == ["/a/notes/"]
