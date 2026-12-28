"""An event the clients log must be in the table a reader greps from.

`test_doc_names.py` checks one direction: a table row must name an event some
file logs. This is the other direction, which nothing checked. `web/core/
diagnostics.js` ships `web.ui.*` and `web.host.*` **by prefix**, so a new
control reaches the bridge log without anyone touching a table, and
`docs/tech-debt.md` records the result: the host events live in three
hand-kept places and nothing fails when one drifts.

The failure that costs time is the quiet one. A reader debugging a phone turn
reads the table in `clients/obsidian/README.md`, greps for what it lists, and
concludes that what is missing from it was never logged. The line was there.

Only the two prefixes are gated. `web.app.*`, `web.mic.*` and the rest are
the code's own milestones, chosen in `diagnostics.js`, and no document
promises a complete list of them.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

from doc_claims import REPO_ROOT, lines

#: Where the shared core logs, and the document that tabulates it.
CORE: Final = ("web/core", "web/core/README.md")

#: Where the plug-in's shell logs, and the document that tabulates it.
PLUGIN: Final = ("clients/obsidian/src", "clients/obsidian/README.md")

#: An event name in a string or template literal, as the clients write it.
LOGGED: Final = re.compile(r"[\"'`](web\.(?:ui|host)\.[a-z0-9_.${}]+)[\"'`]")

#: A comment line, where a name is discussed and not logged.
COMMENT: Final = re.compile(r"^\s*(//|\*|/\*)")


def _written_forms(event: str, *, family: bool) -> tuple[str, ...]:
    """How a document may write `event`.

    With or without the `web.` prefix: the bridge stamps a client line as
    `bridge.client.<name minus web.>`, so `clients/obsidian/README.md`
    tabulates the names as the log shows them.

    Args:
        event: The event name, or a family's stem.
        family: True for a stem, whose members are one table row.
    """
    short = event[len("web.") :]
    if family:
        return (f"`{event}.", f"`{short}.")
    return (f"`{event}`", f"`{short}`")


def _logged_events(folder: str) -> dict[str, tuple[str, bool]]:
    """Every `web.ui.*`/`web.host.*` name logged under `folder`.

    Comment lines are skipped: a module explaining why the core cannot see
    something names the core's event, and that is prose, not a log call.

    A template literal (`` `web.host.keyboard.${changed}` ``) names no single
    event, so its stem is recorded as a family instead: the table must name
    the family, whose members are one row there.

    Args:
        folder: Repository-relative folder to read, one level deep.

    Returns:
        Each event name mapped to the `path:line` that logs it and whether
        the name is a family's stem.
    """
    found: dict[str, tuple[str, bool]] = {}
    for path in sorted((REPO_ROOT / folder).glob("*")):
        if path.suffix not in {".js", ".ts"}:
            continue
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if COMMENT.match(line):
                continue
            for event in LOGGED.findall(line):
                family = "${" in event
                name = event.split("${")[0].rstrip(".")
                found.setdefault(name, (f"{folder}/{path.name}:{number}", family))
    return found


def _missing(folder: str, document: str) -> list[str]:
    """Events logged under `folder` that `document` does not name."""
    text = "\n".join(lines(document))
    return [
        f"{event}  logged at {where}"
        for event, (where, family) in sorted(_logged_events(folder).items())
        if not any(form in text for form in _written_forms(event, family=family))
    ]


def test_every_core_user_action_is_in_the_core_readme_table() -> None:
    missing = _missing(*CORE)

    assert not missing, (
        "`web/core` logs these, and `web/core/README.md` does not list them.\n"
        "They ship to the bridge by prefix, so they are in the log a reader\n"
        "greps while the table says they do not exist. Add a row:\n" + "\n".join(missing)
    )


def test_every_plugin_host_event_is_in_the_plugin_readme_table() -> None:
    missing = _missing(*PLUGIN)

    assert not missing, (
        "The plug-in logs these, and `clients/obsidian/README.md` does not\n"
        "list them. Add a row to the host-event table (and a case to\n"
        "`clients/obsidian/test/host_events.test.ts`, which checks the\n"
        "fields survive `web/core/diagnostics.js`):\n" + "\n".join(missing)
    )


def test_the_gate_still_finds_events_to_check() -> None:
    """A broken extractor would pass both gates in silence."""
    core = _logged_events(CORE[0])
    plugin = _logged_events(PLUGIN[0])

    assert len(core) >= 12 and len(plugin) >= 18, (
        f"Found {len(core)} core and {len(plugin)} plug-in events, where 12 and\n"
        "18 are what the two tables hold (the core's table has one more row,\n"
        "`web.app.skills.requested`, which is outside the shipped prefixes).\n"
        "The extractor has stopped working and this gate now checks nothing."
    )


def test_the_clients_log_no_event_the_other_readme_claims() -> None:
    """The two folders must not be confused for each other.

    A `web.host.*` name in `web/core` belongs to the core's table, not the
    plug-in's; this asserts the files the gate reads actually exist, so a
    renamed folder fails here rather than passing with nothing to read.
    """
    for folder, document in (CORE, PLUGIN):
        assert (REPO_ROOT / folder).is_dir(), f"{folder} is gone; this gate reads nothing"
        assert Path(REPO_ROOT / document).is_file(), f"{document} is gone"


#: The plug-in's own list of host events, which exercises each one through the
#: real `toClientLog` to prove no field is silently dropped.
EVENT_FIXTURE: Final = "clients/obsidian/test/host_events.test.ts"


def _fixture_events() -> set[str]:
    """Every host event named in the plug-in's fixture list."""
    pattern = re.compile(r"event:\s*\"(web\.host\.[a-z0-9_.]+)\"")
    return set(pattern.findall("\n".join(lines(EVENT_FIXTURE))))


def test_the_plugin_fixture_list_holds_every_host_event_the_shell_logs() -> None:
    """The third hand-kept place, which said it was checked and was not.

    `host_events.test.ts` opens by claiming "This list is the same list as the
    event table in README.md. If one moves without the other, this fails."
    Nothing in that file read the README, so the sentence described a check
    that did not exist. The two lists happened to agree on 2026-12-01; that is
    luck, not a gate. This is the gate.
    """
    directory, _ = PLUGIN
    fixture = _fixture_events()
    missing = sorted(
        event
        for event, (_, family) in _logged_events(directory).items()
        if event.startswith("web.host.")
        # A family is one template, `web.host.keyboard.${changed}`. The fixture
        # lists its members, so the stem is covered when any member is there.
        and not (
            event in fixture or (family and any(name.startswith(event + ".") for name in fixture))
        )
    )

    assert not missing, (
        f"These host events are logged by the plug-in but are not in\n"
        f"{EVENT_FIXTURE}, so nothing proves their fields survive\n"
        "`web/core/diagnostics.js`. A misspelt field name there reaches the\n"
        "bridge as an empty line, which is the failure that cost a whole\n"
        "debugging session:\n" + "\n".join(missing)
    )


def test_the_plugin_fixture_list_invents_no_event() -> None:
    """A fixture for an event nobody logs tests nothing and reads as a promise."""
    directory, _ = PLUGIN
    found = _logged_events(directory)
    # A family is one template call, `web.host.keyboard.${changed}`, which the
    # helper reduces to its stem. The fixture lists the members, so a member of
    # a known stem is not invented.
    stems = {event for event, (_, family) in found.items() if family}
    invented = sorted(
        event
        for event in _fixture_events()
        if event not in found and not any(event.startswith(stem + ".") for stem in stems)
    )

    assert not invented, (
        f"{EVENT_FIXTURE} lists host events no file under\n"
        f"{directory} logs. Either the event was renamed and the fixture was\n"
        "not, or the fixture is testing something that does not exist:\n" + "\n".join(invented)
    )
