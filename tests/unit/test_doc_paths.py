"""Every repository path an instruction names must exist.

The failure this catches, measured on 2026-12-01 before the gate existed:
`deploy/GPU-HOST-SETUP.md` told a reader about `src/jarvis/`, renamed on
2026-11-04; four documents sent a reader to `deploy/bridge/bridge.env.example`,
which has never existed. Both are documents a stranger follows.

Records are exempt, and deliberately: a record that says a file was deleted
has to name the deleted file. `doc_claims.py` explains the split.
"""

from __future__ import annotations

import os
import re
from pathlib import PurePath
from typing import Final

from doc_claims import (
    ABSENT_BY_DESIGN,
    NOT_A_PATH,
    Claim,
    backticked,
    documents,
    tracked_files,
)

#: A backticked string holding a slash, which is what a repository path has.
LOOKS_LIKE_A_PATH: Final = re.compile(r"`([A-Za-z0-9_./-]+/[A-Za-z0-9_./-]+)`")

#: Prefixes that mean the string is an address, a shell variable or a home
#: path, none of which this gate can resolve.
NOT_OURS: Final = ("http", "$", "/", "~", "*")


def _directories(tracked: list[str]) -> set[str]:
    """Every directory implied by a tracked path."""
    return {
        str(parent) for path in tracked for parent in PurePath(path).parents if str(parent) != "."
    }


def _resolves(candidate: str, document: str, tracked: list[str], dirs: set[str]) -> bool:
    """Whether `candidate` names something in the tree.

    Three ways, because documents cite paths three ways: in full from the
    repository root, relative to the document itself, and by a tail such as
    `core/observability.py` for a module whose full path is longer. The
    relative form is normalised, so `../design/x.md` in `docs/onprem-jarvis/`
    resolves; without that it stays a literal `..` and never matches.

    Args:
        candidate: The backticked string.
        document: The document it appears in, for the relative form.
        tracked: Every tracked path.
        dirs: Every directory implied by those paths.

    Returns:
        True if any of the three forms names a tracked file or directory.
    """
    if candidate in tracked or candidate in dirs:
        return True

    relative = os.path.normpath(PurePath(PurePath(document).parent, candidate))
    if relative in tracked or relative in dirs:
        return True

    tail = "/" + candidate
    return any(path.endswith(tail) for path in tracked) or any(
        directory.endswith(tail) for directory in dirs
    )


def _excused(candidate: str) -> bool:
    """Whether the tree is not expected to hold `candidate`.

    An excuse matches the whole path, or the start of it when the excuse
    names a directory. Nothing else. The first version asked
    `excuse in candidate`, and `.env` is an excuse, so it excused
    `deploy/bridge/bridge.env.example`: the dead path in this module's own
    docstring, the one the gate was written for. A substring test on paths
    excuses by accident, and the accident is invisible, because a gate that
    excuses too much still passes.

    Args:
        candidate: The backticked string, with trailing punctuation removed.
    """
    for excuse in ABSENT_BY_DESIGN:
        if candidate in (excuse, excuse.rstrip("/")):
            return True
        if excuse.endswith("/") and candidate.startswith(excuse):
            return True
        # A file inside an excused directory, cited in full from the root.
        if not excuse.endswith("/") and candidate.startswith(excuse + "/"):
            return True
    return False


def _unresolved() -> list[Claim]:
    """Every path an instruction names that the tree does not hold."""
    tracked = tracked_files()
    dirs = _directories(tracked)
    found: list[Claim] = []
    for document in documents(records=False):
        for claim in backticked(document, LOOKS_LIKE_A_PATH):
            candidate = claim.text.rstrip("/.,;:")
            if candidate.startswith(NOT_OURS) or NOT_A_PATH.match(candidate):
                continue
            if _excused(candidate) or _resolves(candidate, document, tracked, dirs):
                continue
            found.append(Claim(document, claim.line_number, candidate))
    return found


def test_every_path_an_instruction_names_exists() -> None:
    dead = _unresolved()

    assert not dead, (
        "These instructions name paths the tree does not hold. A reader who\n"
        "follows one of them stops. Correct the path, name the real file, or\n"
        "add it to doc_claims.ABSENT_BY_DESIGN with the reason it is absent:\n"
        + "\n".join(str(claim) for claim in dead)
    )


def test_the_gate_still_has_paths_to_check() -> None:
    """A broken extractor would pass this gate in silence."""
    tracked = tracked_files()
    dirs = _directories(tracked)
    checked = [
        claim
        for document in documents(records=False)
        for claim in backticked(document, LOOKS_LIKE_A_PATH)
        if _resolves(claim.text.rstrip("/.,;:"), document, tracked, dirs)
    ]

    assert len(checked) > 200, (
        f"Only {len(checked)} paths resolved, where about 450 are expected. The\n"
        "extractor or the resolver has stopped working, and this gate is now\n"
        "passing without checking anything."
    )


def test_the_exemption_list_excuses_only_whole_paths_and_segments() -> None:
    """The regression that made this gate green and powerless.

    `_excused` used to ask `excuse in candidate`. `.env` is an excuse, so
    every `*.env.example` path was excused — including the four dead pointers
    to `deploy/bridge/bridge.env.example` named in this module's docstring.
    The gate could not fail on the failure it was written for.
    """
    must_not_be_excused = (
        "deploy/bridge/bridge.env.example",
        "deploy/speech/speech.env.example",
        "src/jarvis/foo.env.example",
        "docs/node_modules_notes.md",
        "src/dist/thing.py",
        "deploy/bridge/.env.example",
    )
    wrongly_excused = [path for path in must_not_be_excused if _excused(path)]

    assert not wrongly_excused, (
        "The exemption list is matching part of a path segment, so this gate\n"
        "cannot fail on a dead pointer that merely contains an excused name:\n"
        + "\n".join(wrongly_excused)
    )

    must_be_excused = (
        ".env",
        "deploy/bridge/.env",
        "tests/browser/node_modules",
        "dist/onprem-jarvis-voice/",
        "runs/2026-11-04/out.json",
        "../../etc/passwd",
        "Obsidian/your-vault/docs",
    )
    wrongly_flagged = [path for path in must_be_excused if not _excused(path)]

    assert not wrongly_flagged, (
        "The exemption list no longer excuses paths a reader legitimately\n"
        "meets and git never holds, so this gate will fail on correct docs:\n"
        + "\n".join(wrongly_flagged)
    )
