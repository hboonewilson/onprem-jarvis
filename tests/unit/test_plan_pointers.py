"""A path naming a plan's directory must name the one it is in.

A plan's directory is a claim about **today**. `docs/plans/active/` says the
work is open; `completed/` says it shipped; `parked/` says it is on hold. So
unlike the path, setting and version gates, this one does **not** exempt
records: the directory inside a path is a present-tense claim even inside a
record.

The failure happened. `plan-audio-session-contention.md` moved to
`completed/` on 2026-11-30 and six files kept pointing at `active/`, including
`web/core/controller.js`, which is where the next person debugging the
microphone starts reading. The reason behind the code was one directory away
and the pointer said it was somewhere it was not.

This gate scans every tracked text file, not only the documents, because five
of those six were source and test files.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

from doc_claims import BINARY_SUFFIXES, REPO_ROOT, tracked_files
from publish_set import DEFINING_FILES, WITHHELD

#: A path that names a plan and the directory it is claimed to be in.
POINTER: Final = re.compile(
    r"docs/plans/(active|completed|parked)/((?:plan|runbook)-[a-z0-9-]+\.md)"
)

#: Built output, which carries its source's comments and fixes itself on the
#: next build, so a stale pointer there is not a defect to edit.
GENERATED: Final = ("clients/obsidian/main.js", "clients/obsidian/dist/")


def _wrong_directory() -> list[str]:
    """Every pointer whose named directory does not hold that plan."""
    tracked = set(tracked_files())
    found: list[str] = []
    for path in sorted(tracked):
        if Path(path).suffix in BINARY_SUFFIXES or path.startswith(GENERATED):
            continue
        for number, line in enumerate(
            (REPO_ROOT / path).read_text(errors="replace").splitlines(), 1
        ):
            for directory, plan in POINTER.findall(line):
                claimed = f"docs/plans/{directory}/{plan}"
                if claimed in tracked:
                    continue
                # The two files that define the publish set have to name what
                # the public tree leaves out, so in that tree their pointer
                # dangles by design -- `publish_set.py` says so in a comment
                # beside the list. Caught on 2026-12-28 by running this suite
                # on the candidate tree rather than on the archive: the
                # publish would have handed a stranger a red suite on their
                # first `pytest`, which the runbook's own section 2.5
                # forbids. The exemption is this narrow on purpose: these two
                # files, naming a path that is actually withheld. Every other
                # pointer in them, and every pointer anywhere else, still
                # fails.
                if path in DEFINING_FILES and claimed.startswith(WITHHELD):
                    continue
                real = [
                    candidate
                    for candidate in tracked
                    if candidate.endswith("/" + plan) and candidate.startswith("docs/plans/")
                ]
                where = real[0] if real else "no such plan anywhere"
                found.append(f"{path}:{number}  says {claimed}\n    it is {where}")
    return found


def test_every_plan_pointer_names_the_directory_the_plan_is_in() -> None:
    wrong = _wrong_directory()

    assert not wrong, (
        "These paths name a plan in a directory it is not in. The directory is\n"
        "a claim about now -- `active/` means open, `completed/` means shipped --\n"
        "so a stale one sends a reader to a file that is not there and tells\n"
        "them the wrong thing about the work:\n" + "\n".join(wrong)
    )


def test_the_gate_still_finds_plan_pointers() -> None:
    """A broken pattern would pass this gate in silence."""
    tracked = set(tracked_files())
    counted = sum(
        len(POINTER.findall((REPO_ROOT / path).read_text(errors="replace")))
        for path in tracked
        if Path(path).suffix not in BINARY_SUFFIXES and not path.startswith(GENERATED)
    )

    assert counted > 15, (
        f"Found only {counted} pointers naming a plan's directory, where about 40\n"
        "are expected. The pattern has stopped matching and this gate is now\n"
        "passing without checking anything."
    )


def test_the_publish_sets_own_definition_is_exempt_and_still_needs_to_be() -> None:
    """The exemption above must stay exercised, or it is dead code that hides.

    An exemption nobody uses is indistinguishable from one that is quietly
    excusing the wrong thing. This asserts the reason for it is still true:
    the files that define the publish set do name a withheld plan, and so
    would fail the gate on the published tree without it.
    """
    citing = [
        f"{path}:{number}"
        for path in sorted(DEFINING_FILES)
        if (REPO_ROOT / path).is_file()
        for number, line in enumerate((REPO_ROOT / path).read_text().splitlines(), 1)
        for directory, plan in POINTER.findall(line)
        if f"docs/plans/{directory}/{plan}".startswith(WITHHELD)
    ]

    assert citing, (
        "No file in publish_set.DEFINING_FILES names a withheld plan any more, "
        "so the exemption in _wrong_directory() excuses nothing and should be "
        "deleted rather than left to excuse something else later."
    )
