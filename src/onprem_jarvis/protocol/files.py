"""The Files tab's payloads: a root's light tree, and how it changes.

A browser asks for a root with `files.sync`; the bridge answers with a whole
snapshot, or only the JSON Patch deltas it missed
(docs/plans/completed/plan-context-tray.md, "Sync").
"""

from __future__ import annotations

from typing import Literal, TypeAlias

from pydantic import ConfigDict, Field

from onprem_jarvis.protocol.base import Payload as _Payload

#: What a file-tree entry is.
EntryKind: TypeAlias = Literal["dir", "file"]


class FilesSyncPayload(_Payload):
    """Ask for a Files root's tree, saying which version the browser holds.

    Attributes:
        root: The root to follow; omitted, the first configured one.
        epoch: The bridge run the browser's tree came from.
        version: The browser's tree version; with `epoch`, the bridge may
            answer with only the deltas since.
    """

    root: str | None = None
    epoch: str | None = None
    version: int | None = Field(default=None, ge=0)


class FilesSnapshotPayload(_Payload):
    """A Files root's whole light tree.

    Attributes:
        root: The root it is for, an absolute path.
        roots: Every root the user may pick.
        epoch: This bridge run; versions from another run do not compare.
        version: The tree's version, counting from zero.
        hash: SHA-256 of the canonical tree (`onprem_jarvis.bridge.file_scan`).
        entries: Path relative to `root` to what it is.
    """

    root: str
    roots: list[str]
    epoch: str
    version: int = Field(ge=0)
    hash: str
    entries: dict[str, EntryKind]


class PatchOp(_Payload):
    """One JSON Patch (RFC 6902) operation on a tree's entries.

    `path` (and `from`, for a move) is a JSON Pointer to one entry: `/` then
    the entry's path with `~` as `~0` and `/` as `~1`. A rename is a `move`.
    """

    model_config = ConfigDict(
        extra="forbid", frozen=True, populate_by_name=True, serialize_by_alias=True
    )

    op: Literal["add", "remove", "replace", "move"]
    path: str
    value: EntryKind | None = None
    from_: str | None = Field(default=None, alias="from")


class FilesDeltaPayload(_Payload):
    """How a Files root's tree changed from version `base` to `version`.

    The browser applies it only if it holds `base` of this `epoch`, then
    checks `hash`; on a gap or a mismatch it asks for a snapshot.
    """

    root: str
    epoch: str
    base: int = Field(ge=0)
    version: int = Field(ge=1)
    hash: str
    patch: list[PatchOp]
