"""The shapes an attachment takes: offered, arriving, and stored.

Separate from the store itself as `turn_record` and `speech_records` are:
the store's own module is then only what it does.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO


@dataclass(frozen=True)
class Accepted:
    """The bridge will take that file, under this id."""

    id: str
    chunk_bytes: int


@dataclass(frozen=True)
class StoredAttachment:
    """One upload, complete and on disk."""

    id: str
    name: str
    bytes: int
    path: Path


@dataclass
class Upload:
    """One upload in progress, and then finished."""

    id: str
    session: str
    name: str
    declared_bytes: int
    path: Path
    handle: BinaryIO | None
    next_seq: int = 0
    written: int = 0
    done: bool = False


def new_id() -> str:
    """An id no client could guess, URL-safe and within the protocol's shape."""
    return secrets.token_urlsafe(24)
