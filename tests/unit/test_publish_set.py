"""A published file may not point at a document the public tree will not hold.

This is the gap that `plan-open-source.md` recorded on 2026-12-01: nobody
chose it, it grew by one comment at a time, and no test watched it, so it was
invisible until it was counted. This test is that watch. It fails on the next
comment that cites a withheld document, which is the only moment the fix is
cheap.

It does not check that a cited document exists; `test_doc_links.py` does that
for wikilinks. It checks the narrower thing publication cares about: a reader
of the public tree must not be sent to a file only this archive has.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from publish_set import (
    DEFINING_FILES,
    WITHHELD,
    searchable_published_files,
    withheld_files,
)


def _withheld_names() -> dict[str, str]:
    """Each withheld document's basename without its suffix, to the full path."""
    return {Path(path).stem: path for path in withheld_files()}


def test_no_published_file_names_a_withheld_document() -> None:
    names = _withheld_names()
    if not names:
        # The published tree is its own publish set, so there is nothing to
        # dangle. This is the normal result in the public repository, where the
        # withheld file is absent by construction. A skip states that in the
        # output; a silent pass would read as proof the gate had run.
        pytest.skip("this checkout withholds nothing, so no pointer can dangle")

    pointers = [
        f"{path}:{number}  ->  {names[name]}"
        for path in searchable_published_files()
        for number, line in enumerate(Path(path).read_text(errors="replace").splitlines(), 1)
        for name in names
        if name in line
    ]

    assert not pointers, (
        "These published files point at documents the public tree will not hold.\n"
        "A stranger reading them is sent to a file that does not exist. Either\n"
        "say the reason in place, or publish the document.\n\n" + "\n".join(pointers)
    )


def test_the_defining_files_are_the_only_exemption() -> None:
    """An exemption list grows unless something counts it."""
    assert {"tests/unit/publish_set.py", "tests/unit/test_publish_set.py"} == DEFINING_FILES, (
        "Only the two files that define the withheld list may name it. Anything\n"
        "else that needs to cite a private document should say the reason in\n"
        "place instead."
    )


def test_every_withheld_path_is_tracked() -> None:
    """A stale entry in `WITHHELD` silently withholds nothing.

    Skipped where nothing is withheld, which is the public repository: there
    every entry is absent on purpose, and reporting that as a stale path would
    fail the stranger's first `pytest`.
    """
    tracked = set(withheld_files())
    if not tracked:
        pytest.skip("this checkout withholds nothing, so no entry can be stale")
    missing = [
        prefix for prefix in WITHHELD if not any(path.startswith(prefix) for path in tracked)
    ]

    assert not missing, (
        "These entries of publish_set.WITHHELD match no tracked file, so they\n"
        "protect nothing. Remove them or correct the path:\n" + "\n".join(missing)
    )


@pytest.mark.parametrize(
    ("path", "withheld"),
    [
        ("docs/plans/active/runbook-open-source-publish.md", True),
        ("docs/plans/completed/plan-open-source.md", False),
        ("docs/plans/completed/plan-ui-overhaul.md", False),
        ("docs/onprem-jarvis/usertest-iphone-1.md", False),
        ("src/onprem_jarvis/bridge/server.py", False),
    ],
)
def test_is_withheld_sorts_a_known_path(path: str, withheld: bool) -> None:
    from publish_set import is_withheld

    assert is_withheld(path) is withheld
