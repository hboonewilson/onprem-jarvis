"""Every `[[wikilink]]` in `docs/` must name a document that exists.

The links were written for an Obsidian vault whose file names carried a
`YYYY-MM-DD_` prefix. The mirror into that vault stopped on 2026-10-23 and the
prefixes went with it, so by 2026-11-20 fourteen files linked to names nothing
had. Obsidian resolves a wikilink by basename from any folder, so the plain
name works in the repository and in the vault; this test keeps it that way,
and keeps dead links out of the published tree.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

DOCS: Final = Path(__file__).resolve().parents[2] / "docs"
LINK: Final = re.compile(r"\[\[([^\]|#]+)")
#: Not links: prose that names the feature itself.
PROSE: Final = frozenset({"wikilinks"})


def _links() -> list[tuple[Path, str]]:
    """Every wikilink in the documentation tree, with the file it is in."""
    found: list[tuple[Path, str]] = []
    for document in sorted(DOCS.rglob("*.md")):
        for name in LINK.findall(document.read_text()):
            target = name.strip()
            if target not in PROSE:
                found.append((document, target))
    return found


def test_every_wikilink_names_a_document_that_exists() -> None:
    names = {document.stem for document in DOCS.rglob("*.md")}

    dead = sorted(
        f"{source.relative_to(DOCS)} -> [[{target}]]"
        for source, target in _links()
        if target not in names
    )

    assert not dead, "Dead wikilinks (use the plain basename, no date prefix):\n" + "\n".join(dead)


def test_the_tree_still_has_links_to_check() -> None:
    """A regex that stops matching would make the test above pass by accident."""
    assert len(_links()) > 20
