"""A document that states the protocol version states the current one.

This drift is proven twice. `ARCHITECTURE.md` carried v10 while the code was
at v12, corrected by hand on 2026-11-30. `docs/onprem-jarvis/spec-v0-1.md`
said "The wire protocol is at v10" when it was at 12, found by this gate on
2026-12-01.

The version is the one number a client and the bridge must agree on exactly:
`protocol/codec.py` refuses a frame whose `v` differs, with no negotiation. So
a document naming the wrong one tells a reader to build a client the bridge
will refuse.

A document may still describe an older version, because the history matters —
v3 brought sentence-streamed playback, and v10 deliberately did not move for
slice 7. Such a sentence carries a marker that says it is history. A bare
claim about the present does not.
"""

from __future__ import annotations

import re
from typing import Final

from doc_claims import lines

from onprem_jarvis.protocol.messages import PROTOCOL_VERSION

#: Documents that tell a reader which protocol version this tree speaks.
#: Each one must name the current version, so that a reader who finds the
#: number in any of them finds the same number.
MUST_STATE_THE_VERSION: Final = (
    "ARCHITECTURE.md",
    "docs/design/design-client-protocol.md",
    "docs/onprem-jarvis/spec-v0-1.md",
    "web/core/README.md",
)

#: A version next to the word protocol, which is a claim about this protocol.
#: Bounded to one clause, so a later sentence's number is not captured.
#:
#: Two near misses the first draft caught, both in `spec-v0-1.md`: `v0.1` is
#: the product's version, not the protocol's, and `/v1/chat/completions` is a
#: URL path. So the number may not be followed by a dot AND a digit, and may
#: not be preceded by a slash. The dot alone is fine: `v12.` ends a sentence,
#: and a first draft that rejected it made the gate pass on a stale document.
CLAIM: Final = re.compile(
    r"\b(?:wire )?protocol[^.\n]{0,24}?(?<![/\w])v(\d+)(?!\.\d)",
    re.IGNORECASE,
)

#: Words that mark a sentence as history rather than a claim about now.
HISTORICAL: Final = (
    "was",
    "were",
    "stayed",
    "shipped",
    "then",
    "deliberately",
    "until",
    "older",
    "before",
    "no longer",
    "202",  # any dated claim, e.g. 2026-11-04
)


def _claims(document: str) -> list[tuple[int, int, str]]:
    """Every protocol-version claim in `document`, with its line."""
    return [
        (number, int(found), line)
        for number, line in enumerate(lines(document), 1)
        for found in CLAIM.findall(line)
    ]


def test_each_document_that_states_the_protocol_version_states_the_current_one() -> None:
    wrong = [
        f"{document}:{number}  says v{version}, the code says "
        f"v{PROTOCOL_VERSION}\n    {line.strip()}"
        for document in MUST_STATE_THE_VERSION
        for number, version, line in _claims(document)
        if version != PROTOCOL_VERSION and not any(marker in line.lower() for marker in HISTORICAL)
    ]

    assert not wrong, (
        "These documents claim a protocol version the code does not speak. A\n"
        "client built to one of them is refused by `protocol/codec.py`, which\n"
        "compares `v` exactly. Correct the number, or say plainly that the\n"
        "sentence is about an older version:\n" + "\n".join(wrong)
    )


def test_each_of_those_documents_names_the_current_version() -> None:
    """A document may not drop the version instead of correcting it."""
    silent = [
        document
        for document in MUST_STATE_THE_VERSION
        if not any(version == PROTOCOL_VERSION for _, version, _ in _claims(document))
    ]

    assert not silent, (
        f"These documents are listed as stating the protocol version, but none\n"
        f"of them names the current v{PROTOCOL_VERSION}. Either they went stale, or\n"
        "the version moved and they were not updated:\n" + "\n".join(silent)
    )
