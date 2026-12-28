"""The list of documentation gates is held to the gates that exist.

The gates hold documents to the tree. Nothing held the list of gates, so it
drifted the same way: `AGENTS.md` said "five gates" where there were
thirteen, and its section 7 checklist named five of them. The two it left out
first were `test_doc_events.py` and `test_doc_protocol_fields.py` -- exactly
the two a new logged event or a new protocol field trips. A contributor ran
the five they were given, saw green, pushed, and failed on a gate they had
never been shown.

So the list lives in `doc_claims.DOC_GATES` and this module holds three
things to it: the files exist, no gate is missing from the list, and
`AGENTS.md` names every one.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from doc_claims import DOC_GATES, REPO_ROOT, lines

#: The document that tells an agent which gates to run.
MANUAL: Final = "AGENTS.md"

#: Where gates live. Anything here importing `doc_claims` is a gate.
GATE_DIRS: Final = ("tests/unit", "tests/unit/deploy")


def _gates_on_disk() -> set[str]:
    """Every test under `GATE_DIRS` that imports the shared extractor."""
    found: set[str] = set()
    for folder in GATE_DIRS:
        for path in sorted((REPO_ROOT / folder).glob("test_*.py")):
            if "doc_claims" in path.read_text():
                found.add(f"{folder}/{path.name}")
    return found


def test_every_listed_gate_exists() -> None:
    missing = [gate for gate in DOC_GATES if not Path(REPO_ROOT / gate).is_file()]

    assert not missing, (
        "`doc_claims.DOC_GATES` lists files the tree does not hold. A renamed\n"
        "or deleted gate leaves a checklist that cannot run:\n" + "\n".join(missing)
    )


def test_no_gate_is_missing_from_the_list() -> None:
    """A new gate must join the list, or nobody is told to run it."""
    unlisted = sorted(_gates_on_disk() - set(DOC_GATES))

    assert not unlisted, (
        "These tests import `doc_claims`, so they are documentation gates, and\n"
        "`doc_claims.DOC_GATES` does not list them. Add them there, so the\n"
        f"{MANUAL} checklist runs them:\n" + "\n".join(unlisted)
    )


def test_the_manual_names_every_gate() -> None:
    """The checklist a contributor is given must be the whole set."""
    text = "\n".join(lines(MANUAL))
    unnamed = [gate for gate in DOC_GATES if gate not in text]

    assert not unnamed, (
        f"{MANUAL} does not name these gates, so a contributor who follows its\n"
        "checklist pushes a change that fails on a gate they never saw. Add\n"
        "them to the section 7 checklist:\n" + "\n".join(unnamed)
    )


def test_the_gate_still_finds_gates_to_check() -> None:
    """A broken reader would pass all three checks in silence."""
    found = _gates_on_disk()

    assert len(found) >= 10, (
        f"Found only {len(found)} gates importing `doc_claims`, where at least\n"
        "ten are expected. The reader has stopped working and this module now\n"
        "checks nothing."
    )
