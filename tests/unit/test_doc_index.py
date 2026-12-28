"""The `docs/onprem-jarvis/` index lists every document beside it.

`docs/onprem-jarvis/README.md` is the index of that directory, and `AGENTS.md`
sends a reader to it. An index with a missing row is worse than one with a
wrong row: the reader cannot know the document exists, so they never find out
it is wrong either. The failure this catches, measured on 2026-12-01 before
the gate existed: `guide-gpu-speech-licenses.md` had been in the directory
since 2026-11-19 and appeared in no row of the index.

`test_doc_paths.py` already checks backticked paths in the instructions. This
gate works the other way round, from the directory to the index, and reads
the names the index gives in prose as well as in backticks.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

from doc_claims import lines, tracked_files

#: The directory this gate indexes, relative to the repository root.
DOCS_DIR: Final = "docs/onprem-jarvis"

#: The index itself, which has no row of its own.
INDEX: Final = f"{DOCS_DIR}/README.md"

#: A Markdown file name as the index writes one, with or without a directory
#: in front of it and with or without backticks. A glob such as `plan-*.md`
#: deliberately does not match: it names a family, not a document.
DOCUMENT_NAME: Final = re.compile(r"([A-Za-z0-9_./-]*[A-Za-z0-9_-]\.md)")


def _names_the_index_gives() -> set[str]:
    """Every Markdown file name the index mentions, by base name.

    A row may wrap over several lines, and may cite a document with a
    directory in front of it, so every name on every line counts and only the
    base name is kept.
    """
    return {Path(found).name for line in lines(INDEX) for found in DOCUMENT_NAME.findall(line)}


def _documents_in_the_directory() -> set[str]:
    """Every tracked Markdown file in `DOCS_DIR`, by base name, bar the index."""
    prefix = f"{DOCS_DIR}/"
    return {
        Path(path).name
        for path in tracked_files()
        if path.startswith(prefix) and path.endswith(".md") and path != INDEX
    }


def _tracked_base_names() -> set[str]:
    """Every tracked file's base name, so a row may point outside `DOCS_DIR`."""
    return {Path(path).name for path in tracked_files()}


def test_the_index_lists_every_document_in_its_directory() -> None:
    missing = sorted(_documents_in_the_directory() - _names_the_index_gives())

    assert not missing, (
        f"{INDEX} is the index of its own directory, and these documents are\n"
        "in no row of it. A reader cannot find what the index does not name.\n"
        "Add a row, with the one-line description the document earns:\n" + "\n".join(missing)
    )


def test_every_document_the_index_names_exists() -> None:
    dead = sorted(_names_the_index_gives() - _tracked_base_names())

    assert not dead, (
        f"{INDEX} names these documents and the tree holds none of them.\n"
        "Correct the name, or drop the row:\n" + "\n".join(dead)
    )


def test_the_gate_still_has_documents_to_check() -> None:
    """A broken extractor would pass both gates above in silence."""
    found = _documents_in_the_directory()

    assert len(found) > 10, (
        f"Only {len(found)} documents found in {DOCS_DIR}, where about 16 are\n"
        "expected. The extractor has stopped working, and this gate is now\n"
        "passing without checking anything."
    )
