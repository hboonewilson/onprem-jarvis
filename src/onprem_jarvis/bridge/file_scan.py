"""The Files tab's light tree: which names are under a root, and its hash.

Only names and kinds (folder or file) are read, never contents; the agent
reads a file itself when its path goes with a turn. Hidden from the tree:
dotfiles and dot-folders (`.git`, `.env*`, `.obsidian`), dependency and build
folders, and symlinks, which could lead outside the root
(docs/plans/completed/plan-context-tray.md).

The hash lets the browser check that its copy, built from a snapshot and
deltas, is the bridge's: SHA-256 over `path NUL kind LF` for every entry,
sorted by code point. `web/core/files.js` computes the same.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Final, Literal

from onprem_jarvis.core.observability import get_logger, log_fields

logger = get_logger(__name__)

Kind = Literal["dir", "file"]

#: Folders never worth showing: dependencies, caches and build output.
IGNORED_NAMES: Final = frozenset(
    {"node_modules", "__pycache__", "dist", "build", "venv", "site-packages"}
)
#: Bounds one tree; the two roots today hold about 1,200 entries.
MAX_ENTRIES: Final = 20_000


def is_hidden(relative: str) -> bool:
    """True when any part of `relative` is a dot-name or an ignored folder."""
    return any(part.startswith(".") or part in IGNORED_NAMES for part in relative.split("/"))


def _shown(name: str) -> bool:
    if name.startswith(".") or name in IGNORED_NAMES:
        return False
    try:
        name.encode("utf-8")  # names that are not valid UTF-8 cannot be hashed alike
    except UnicodeEncodeError:
        return False
    return True


def scan(root: Path, *, limit: int = MAX_ENTRIES) -> dict[str, Kind]:
    """The light tree under `root`: relative POSIX path to kind.

    Unreadable folders are skipped; a missing root is empty.
    """
    entries: dict[str, Kind] = {}
    pending = [""]
    while pending:
        relative = pending.pop()
        try:
            listing = os.scandir(root / relative)
        except OSError:
            continue
        with listing:
            for item in listing:
                if not _shown(item.name) or item.is_symlink():
                    continue
                path = f"{relative}/{item.name}" if relative else item.name
                if item.is_dir(follow_symlinks=False):
                    entries[path] = "dir"
                    pending.append(path)
                elif item.is_file(follow_symlinks=False):
                    entries[path] = "file"
                if len(entries) >= limit:
                    logger.warning("bridge.files.truncated", extra=log_fields(entries=limit))
                    return entries
    return entries


def tree_hash(entries: Mapping[str, str]) -> str:
    """SHA-256 hex of the canonical tree; Python sorts `str` by code point."""
    digest = hashlib.sha256()
    for path in sorted(entries):
        digest.update(f"{path}\0{entries[path]}\n".encode())
    return digest.hexdigest()
