"""What an uploaded file is called on disk.

This is a legibility concern, not a safety one. Each upload lands in its own
`<id>/` directory (`attachment_store`), and that is what makes a name
collision or an escape impossible. The name only decides whether the agent
sees `report.pdf` or an opaque id, so this module takes whatever the user
called the file and reduces it to something a filesystem can hold.
"""

from __future__ import annotations

from typing import Final

#: A stored name is cut to this, keeping its suffix.
MAX_NAME_CHARS: Final = 120
#: Past this, a dotted tail is part of the name rather than a suffix:
#: `archive.averylongpretendextension` is a name.
_MAX_SUFFIX_CHARS: Final = 16
#: What a name with nothing usable in it becomes.
_FALLBACK_NAME: Final = "attachment"


def safe_name(offered: str) -> str:
    """A name a filesystem can hold, from whatever the client offered.

    Args:
        offered: What the user calls the file.

    Returns:
        The last path component, without separators, control characters or a
        leading-dots-only name, cut to `MAX_NAME_CHARS` with its suffix kept.
        `attachment` when nothing usable is left.
    """
    # Both separators, whoever's machine it came from.
    last = offered.replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = "".join(ch for ch in last if ch.isprintable()).strip()
    if not cleaned or cleaned.strip(".") == "":
        return _FALLBACK_NAME
    return _cut(cleaned)


def _cut(name: str) -> str:
    """`name` within `MAX_NAME_CHARS`, keeping a suffix short enough to be one."""
    if len(name) <= MAX_NAME_CHARS:
        return name
    stem, dot, suffix = name.rpartition(".")
    if dot and stem and len(suffix) <= _MAX_SUFFIX_CHARS:
        return f"{stem[: MAX_NAME_CHARS - len(suffix) - 1]}.{suffix}"
    return name[:MAX_NAME_CHARS]
