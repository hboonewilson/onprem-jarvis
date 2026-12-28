"""A repository path a script prints or reads must exist.

`test_doc_paths.py` reads Markdown only. These paths are worse when stale,
because a script names one in the message it prints when the reader is
*already stuck*: `scripts/bridge-preflight.sh` told them to copy
`deploy/bridge/bridge.env.example`, a file that has never existed, at the
moment they had just learned their `.env` was missing.

Three scripts carried that name on 2026-12-01. Two were found by reading; the
third, in `scripts/gateway-probe.py`, was found by this gate.

Comment lines are skipped: a script explaining a layout names paths it does
not use, and that is prose.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePath
from typing import Final

from doc_claims import ABSENT_BY_DESIGN, REPO_ROOT, tracked_files

#: A path rooted at one of this repository's own top-level directories. Only
#: these, because a bare `foo/bar` in a shell script is as likely to be a
#: remote path, a URL fragment or a container path.
ROOTED: Final = re.compile(
    r"(?<![\w/.$-])((?:deploy|docs|src|tests|web|clients|scripts|reference|requirements)"
    r"/[A-Za-z0-9_./-]+)"
)

#: Files this gate reads: the repository's own tooling.
SCRIPT_SUFFIXES: Final = frozenset({".sh", ".py"})


def _scripts() -> list[str]:
    """Tracked scripts under `scripts/`, plus the check suite."""
    return [
        path
        for path in tracked_files()
        if path.startswith("scripts/") and Path(path).suffix in SCRIPT_SUFFIXES
    ]


def _directories(tracked: list[str]) -> set[str]:
    """Every directory implied by a tracked path."""
    return {
        str(parent) for path in tracked for parent in PurePath(path).parents if str(parent) != "."
    }


def _unresolved() -> list[str]:
    """Every repository path a script names that the tree does not hold."""
    tracked = tracked_files()
    known = set(tracked) | _directories(tracked)
    found: list[str] = []
    for path in _scripts():
        for number, line in enumerate(
            (REPO_ROOT / path).read_text(errors="replace").splitlines(), 1
        ):
            if line.lstrip().startswith("#"):
                continue
            for match in ROOTED.findall(line):
                candidate = match.rstrip("/.,;:\"'")
                if candidate in known:
                    continue
                if any(
                    candidate == excuse or candidate.startswith(excuse) or excuse in candidate
                    for excuse in ABSENT_BY_DESIGN
                ):
                    continue
                found.append(f"{path}:{number}  {candidate}")
    return found


def test_every_repository_path_a_script_names_exists() -> None:
    dead = _unresolved()

    assert not dead, (
        "These scripts name paths the tree does not hold. A script's message is\n"
        "read when the reader is already stuck, so a wrong path there costs more\n"
        "than one in a document. Correct it, or add it to\n"
        "doc_claims.ABSENT_BY_DESIGN with the reason it is absent:\n" + "\n".join(dead)
    )


def test_the_gate_still_has_script_paths_to_check() -> None:
    """A broken pattern would pass this gate in silence."""
    tracked = tracked_files()
    known = set(tracked) | _directories(tracked)
    counted = sum(
        1
        for path in _scripts()
        for line in (REPO_ROOT / path).read_text(errors="replace").splitlines()
        if not line.lstrip().startswith("#")
        for match in ROOTED.findall(line)
        if match.rstrip("/.,;:\"'") in known
    )

    assert counted > 20, (
        f"Only {counted} script paths resolved, where about 36 are expected. The\n"
        "pattern has stopped matching and this gate is now passing without\n"
        "checking anything."
    )
