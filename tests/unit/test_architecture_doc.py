"""`ARCHITECTURE.md` counts files, so the counts are held to the tree.

Section 5 says the page's shell and the client core hold ten and 27 modules.
A number in prose is the most perishable thing a document can contain: it was
"about thirty" until 2026-12-01, by which time it was 37, and nothing noticed
because "about" cannot be wrong.

So the number is exact now, and this test is why that is safe. The rule this
follows: do not write a count into a document unless something counts it.
"""

from __future__ import annotations

import re
from typing import Final

from doc_claims import REPO_ROOT, lines

DOCUMENT: Final = "ARCHITECTURE.md"

#: The sentence in section 5 that counts the browser client's modules.
COUNTS: Final = re.compile(
    r"have grown into (\d+): (\w+) in the page's\n?\s*shell and (\d+) in the core",
)

#: Words this project writes for small numbers, so the prose reads as prose.
WORDS: Final = {
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "nine": 9,
    "eight": 8,
}


def _stated() -> tuple[int, int, int]:
    """The three numbers section 5 states: total, shell, core."""
    found = COUNTS.search("\n".join(lines(DOCUMENT)))
    assert found, (
        f"{DOCUMENT} no longer holds the sentence that counts the browser\n"
        "client's modules. If it was reworded, reword this test with it; if the\n"
        "count was removed, delete this test and say so."
    )
    total, shell, core = found.groups()
    return int(total), WORDS.get(shell.lower(), -1), int(core)


def _counted() -> tuple[int, int]:
    """The modules really there: the shell's, then the core's."""
    shell = sorted((REPO_ROOT / "web").glob("*.js"))
    core = sorted((REPO_ROOT / "web" / "core").glob("*.js"))
    return len(shell), len(core)


def test_the_module_counts_in_section_5_match_the_tree() -> None:
    stated_total, stated_shell, stated_core = _stated()
    shell, core = _counted()

    assert (stated_shell, stated_core, stated_total) == (shell, core, shell + core), (
        f"{DOCUMENT} section 5 says {stated_total} modules, {stated_shell} in the\n"
        f"shell and {stated_core} in the core. The tree holds {shell + core}, "
        f"{shell} and {core}.\n"
        "Correct the sentence. A number in prose needs something that counts it,\n"
        "which is this test."
    )


def test_the_number_word_is_one_this_test_knows() -> None:
    """A reworded count must not read as zero."""
    _, stated_shell, _ = _stated()

    assert stated_shell > 0, (
        "The shell's count in ARCHITECTURE.md section 5 is written as a word\n"
        "this test cannot read, so it compared against -1. Add it to WORDS in\n"
        "this file, or write the number as digits."
    )
