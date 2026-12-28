"""Every filesystem operation the attachment store makes, and its modes.

Gathered here because the mode discipline is the part worth reading twice: an
attachment is the user's own file, on a machine the agent shares, so nothing
may exist even briefly at a mode wider than it should be. A `chmod` after the
fact leaves exactly that window, so the mode goes to `mkdir` and to `open`.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import BinaryIO, Final

#: An upload is readable and writable by the bridge, and by nobody else.
FILE_MODE: Final = 0o600
#: The root and each upload's folder: enterable by the bridge alone.
DIR_MODE: Final = 0o700


def ensure_root(root: Path) -> None:
    """Create `root` closed if it is not there already.

    Raises:
        OSError: It could not be created.
    """
    root.mkdir(mode=DIR_MODE, parents=True, exist_ok=True)


def make_folder(root: Path, name: str) -> Path:
    """Create and return `root/name`, closed, failing if it exists.

    Each upload gets its own folder, and that is what makes a name collision
    or an escape impossible, whatever the client called the file.

    Raises:
        OSError: It exists already, or could not be created.
    """
    folder = root / name
    folder.mkdir(mode=DIR_MODE)
    return folder


def open_closed(path: Path) -> BinaryIO:
    """Create `path` already closed to everyone else, and open it for writing.

    `O_CREAT` with the mode, rather than a `chmod` afterwards, and `O_EXCL`,
    so this never writes over a file that is already there.

    Raises:
        OSError: It exists already, or could not be created.
    """
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, FILE_MODE)
    return os.fdopen(descriptor, "wb")


def remove(entry: Path) -> None:
    """Delete a file or a whole folder, whichever `entry` is.

    A symbolic link is unlinked, never followed: a link into the root is a
    link to be removed, not a tree to walk.
    """
    if entry.is_dir() and not entry.is_symlink():
        shutil.rmtree(entry, ignore_errors=True)
    else:
        entry.unlink(missing_ok=True)


def clear(root: Path) -> int:
    """Delete everything in `root`.

    Returns:
        How many entries were removed.
    """
    removed = 0
    for entry in sorted(root.iterdir()):
        remove(entry)
        removed += 1
    return removed
