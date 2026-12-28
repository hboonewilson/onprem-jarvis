"""A name an instruction prints must exist in the tree.

Two kinds of name a reader copies straight out of a document and uses:

- A **setting**, which they put in a `.env`. A setting that no code reads does
  nothing, silently, and the reader concludes the feature is broken.
- An **event name**, which they grep the bridge's log for. `deploy/` runbooks
  and two READMEs hold tables of them, kept by hand. `docs/tech-debt.md`
  records that a `web.host.*` event ships by prefix, so nothing fails when one
  is added and a table is not updated. This is the other half of that: nothing
  failed when a table named an event the code never logs.

Records are exempt. A finding from October may name a setting since renamed;
that is what makes it a record.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

from doc_claims import REPO_ROOT, backticked, documents, tracked_files

#: Suffixes of files that can define a setting or log an event.
CODE_SUFFIXES: Final = frozenset(
    {".py", ".js", ".mjs", ".ts", ".mts", ".yaml", ".yml", ".sh", ".example", ".json"}
)

#: A backticked UPPER_SNAKE name, which is how this project writes a setting.
SETTING: Final = re.compile(r"`([A-Z][A-Z0-9_]{3,})`")

#: A backticked dotted event name. The first segment is the service, not the
#: Python module (AGENTS.md §5). `speech` was missing from this list until
#: 2026-12-03, so the 19 `speech.*` names the speech runbooks and three design
#: documents print were ungated -- while AGENTS.md claimed every event name an
#: instruction prints must exist. They all did exist; nothing held them to it.
EVENT: Final = re.compile(r"`((?:web|bridge|speech|client|stub)\.[a-z0-9_]+(?:\.[a-z0-9_]+)+)`")

#: The bridge stamps a client's event as `bridge.client.<event>`
#: (`bridge/client_log.py`), so that name is built at runtime and is not a
#: literal anywhere. Resolve it by the client-side name it is built from.
CLIENT_STAMP: Final = "bridge.client."

#: Settings a document names that this tree does not and must not define,
#: with the reason. A reader meets each one somewhere else.
FOREIGN_SETTINGS: Final = {
    "GIT_AUTHOR_NAME": "git's own, set for the plug-in's e2e fixture vault",
    "GIT_AUTHOR_EMAIL": "git's own",
    "GIT_COMMITTER_NAME": "git's own",
    "GIT_COMMITTER_EMAIL": "git's own",
    "OBSIDIAN_EMAIL": "the reader's Obsidian account, for the e2e run",
    "OBSIDIAN_PASSWORD": "the reader's Obsidian account, for the e2e run",
    "ERR_CONNECTION_REFUSED": "a browser error constant, quoted as a symptom",
    "RELAY_URL": "a setting of the unbuilt hosted relay, named in the epic",
    "UPPER_SNAKE": "prose in AGENTS.md naming the convention itself",
}


def _code() -> str:
    """Every tracked source and configuration file, concatenated."""
    return "\n".join(
        (REPO_ROOT / path).read_text(errors="replace")
        for path in tracked_files()
        if Path(path).suffix in CODE_SUFFIXES
    )


def test_every_setting_an_instruction_names_is_read_by_the_tree() -> None:
    code = _code()
    orphans = [
        str(claim)
        for document in documents(records=False)
        for claim in backticked(document, SETTING)
        if claim.text not in FOREIGN_SETTINGS and claim.text not in code
    ]

    assert not orphans, (
        "These instructions name settings no file in this tree reads. A reader\n"
        "who sets one gets silence. Correct the name, or add it to\n"
        "FOREIGN_SETTINGS with the reason it belongs to something else:\n" + "\n".join(orphans)
    )


def test_every_event_an_instruction_names_is_logged_by_the_tree() -> None:
    code = _code()
    orphans = []
    for document in documents(records=False):
        for claim in backticked(document, EVENT):
            name = claim.text
            if name.startswith(CLIENT_STAMP):
                # Built at runtime from the client's own event name.
                name = name[len(CLIENT_STAMP) :]
            if name not in code:
                orphans.append(str(claim))

    assert not orphans, (
        "These instructions name log events no file in this tree logs. A reader\n"
        "greps the bridge's log for one and finds nothing, which reads as a\n"
        "fault in the bridge. Correct the name, or delete the row:\n" + "\n".join(orphans)
    )


def test_the_gates_still_have_names_to_check() -> None:
    """A broken extractor would pass both gates in silence."""
    settings = sum(len(backticked(document, SETTING)) for document in documents(records=False))
    events = sum(len(backticked(document, EVENT)) for document in documents(records=False))

    assert settings > 200 and events > 100, (
        f"Found {settings} settings and {events} events, where about 265 and 120\n"
        "are expected (measured 2026-12-03). The extractor has stopped working\n"
        "and these gates are now passing without checking anything."
    )
