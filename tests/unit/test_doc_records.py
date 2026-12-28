"""Every record names its own date.

A record is true as of a date, and that is the whole difference between a
record and an instruction (`doc_claims.py`). A record without a date cannot be
read as a record: an agent meets October numbers, finds nothing saying when
they were taken, and treats them as a claim about today. The research on stale
instruction files is exactly this failure — agents act on guidance and never
ask how old it is (arXiv 2611.09802).

So the date is not decoration. It is the one thing that makes the document
safe to keep. Three records had none on 2026-12-01, found by this gate.

The gate reads the first lines only, because a date buried in section 7 does
not reach a reader who stops at the summary.
"""

from __future__ import annotations

import re
from typing import Final

from doc_claims import RECORD_PREFIXES, documents, lines

#: An ISO date, which is the only form this project writes.
DATE: Final = re.compile(r"\b20\d\d-\d\d-\d\d\b")

#: How many lines count as the head of a document.
HEAD_LINES: Final = 8


def test_every_record_names_its_date_in_its_opening_lines() -> None:
    undated = [
        document
        for document in documents(records=True)
        if not DATE.search("\n".join(lines(document)[:HEAD_LINES]))
    ]

    assert not undated, (
        f"These records do not name a date in their first {HEAD_LINES} lines, so a\n"
        "reader cannot tell what they are still true of. Add the date the work\n"
        "happened, taken from the document itself or from its first commit:\n" + "\n".join(undated)
    )


def test_the_record_prefixes_all_match_something() -> None:
    """A prefix that matches nothing silently exempts nothing."""
    found = documents(records=True)
    empty = [
        prefix
        for prefix in RECORD_PREFIXES
        if not any(document.startswith(prefix) for document in found)
    ]

    assert not empty, (
        "These entries of doc_claims.RECORD_PREFIXES match no document, so the\n"
        "instruction gates are checking files nobody meant them to, or these\n"
        "prefixes are stale:\n" + "\n".join(empty)
    )
