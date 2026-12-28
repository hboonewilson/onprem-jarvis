"""One connection's Files tab: snapshot or missed deltas, then live deltas."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from onprem_jarvis.bridge.channel import BrowserChannel
from onprem_jarvis.bridge.file_scan import Kind, tree_hash
from onprem_jarvis.bridge.file_sync import FilesFollower
from onprem_jarvis.bridge.file_tree import FileTrees
from onprem_jarvis.bridge.redaction import Redactor
from onprem_jarvis.protocol import FilesSyncPayload

from .fake_turn_deps import RecordingSink

#: Shaped like a GitHub token: the redactor would rewrite it if it could.
TOKENISH = "ghp_" + "a" * 30 + ".md"


class Disk:
    def __init__(self) -> None:
        self.trees: dict[str, dict[str, Kind]] = {"/a": {"x.md": "file"}, "/b": {}}

    def __call__(self, root: Path) -> dict[str, Kind]:
        return dict(self.trees[str(root)])


def rig() -> tuple[Disk, FileTrees, FilesFollower, RecordingSink]:
    disk = Disk()
    trees = FileTrees([Path("/a"), Path("/b")], epoch="e1", scanner=disk)
    sink = RecordingSink()
    return disk, trees, FilesFollower(trees, BrowserChannel(sink, Redactor())), sink


def sent(sink: RecordingSink) -> list[dict[str, Any]]:
    return [json.loads(frame) for frame in sink.frames if isinstance(frame, str)]


def test_first_sync_is_a_snapshot_of_the_default_root() -> None:
    _, _, follower, sink = rig()

    asyncio.run(follower.sync(FilesSyncPayload()))

    [message] = sent(sink)
    assert message["type"] == "files.snapshot"
    assert message["payload"] == {
        "root": "/a",
        "roots": ["/a", "/b"],
        "epoch": "e1",
        "version": 0,
        "hash": tree_hash({"x.md": "file"}),
        "entries": {"x.md": "file"},
    }


def test_resync_from_a_known_version_sends_only_the_missed_deltas() -> None:
    disk, trees, follower, sink = rig()

    async def scenario() -> None:
        disk.trees["/a"] = {"y.md": "file"}
        await trees.refresh("/a")
        await follower.sync(FilesSyncPayload(root="/a", epoch="e1", version=0))

    asyncio.run(scenario())

    assert [(m["type"], m["payload"]["base"], m["payload"]["version"]) for m in sent(sink)] == [
        ("files.delta", 0, 1)
    ]


def test_after_syncing_the_roots_changes_are_pushed() -> None:
    disk, trees, follower, sink = rig()

    async def scenario() -> None:
        await follower.sync(FilesSyncPayload())
        disk.trees["/a"] = {"x.md": "file", "new.md": "file"}
        await trees.refresh("/a")

    asyncio.run(scenario())

    delta = sent(sink)[-1]
    assert delta["type"] == "files.delta"
    assert delta["payload"]["patch"] == [{"op": "add", "path": "/new.md", "value": "file"}]


def test_picking_another_root_stops_the_first_ones_deltas() -> None:
    disk, trees, follower, sink = rig()

    async def scenario() -> None:
        await follower.sync(FilesSyncPayload(root="/a"))
        await follower.sync(FilesSyncPayload(root="/b"))
        disk.trees["/a"] = {}
        await trees.refresh("/a")

    asyncio.run(scenario())

    assert [m["payload"]["root"] for m in sent(sink)] == ["/a", "/b"]


def test_closed_follower_hears_nothing() -> None:
    disk, trees, follower, sink = rig()

    async def scenario() -> None:
        await follower.sync(FilesSyncPayload())
        follower.close()
        follower.close()
        disk.trees["/a"] = {}
        await trees.refresh("/a")

    asyncio.run(scenario())

    assert len(sent(sink)) == 1


def test_an_unknown_root_is_refused() -> None:
    _, _, follower, sink = rig()

    asyncio.run(follower.sync(FilesSyncPayload(root="/etc")))

    [message] = sent(sink)
    assert (message["type"], message["payload"]["code"]) == ("error", "files_unavailable")


def test_file_names_are_sent_unredacted_so_hashes_match() -> None:
    disk, trees, follower, sink = rig()
    disk.trees["/a"] = {TOKENISH: "file"}
    asyncio.run(trees.refresh("/a"))

    asyncio.run(follower.sync(FilesSyncPayload()))

    assert sent(sink)[0]["payload"]["entries"] == {TOKENISH: "file"}
