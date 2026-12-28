"""A variable Compose substitutes must be documented where it is substituted.

`compose.yaml` uses five variables twice over: the bridge reads them as
environment, and Compose also substitutes them into the file itself to build
the mounts. That second use is the trap, because Compose substitutes from the
`.env` beside the compose file it was given, not from the repository root. A
reader who puts `FILES_ROOT_1` in the other `.env` gets no error: the mount
falls back to a throwaway path and the Files tab is simply empty.

Measured on 2026-12-01: `deploy/bridge/RUNBOOK.md` §0 named two of the five
and stated the rule backwards, `deploy/logging/RUNBOOK.md` step 3 wrote
`BRIDGE_LOG_DIR` into the root `.env` while restarting through the other
compose path, and `deploy/RELAY-HOST-SETUP.md` mixed both forms in one table.

So this gate holds the list in the runbook equal to the list in the file.
Adding a sixth mount variable to `compose.yaml` fails here until §0 says a
reader must keep it in the matching `.env`.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

import pytest

#: The service whose variables an operator sets by hand.
BRIDGE_SERVICE: Final = "bridge"
#: The runbook that owns the "which `.env`" rule, and the section that does.
RUNBOOK: Final = Path("deploy") / "bridge" / "RUNBOOK.md"
SECTION_HEADING: Final = "## 0."
#: `${NAME}` or `${NAME:-default}` as Compose writes it.
SUBSTITUTION: Final = re.compile(r"\$\{([A-Z][A-Z0-9_]*)")
#: Names this gate judges as "listed": the mount variables it is about. A
#: variable outside this set may appear in the section for another reason
#: (`BRIDGE_PORT` names a port, not a mount) without being a stale entry.
SUBSTITUTION_CANDIDATES: Final = frozenset(
    {
        "ATTACHMENTS_ROOT",
        "BRIDGE_LOG_DIR",
        "BRIDGE_USER",
        "FILES_ROOT_1",
        "FILES_ROOT_2",
        "FILES_ROOT_3",
    }
)


def _service_block(compose_text: str, name: str) -> str:
    """The lines of one service in `compose.yaml`, by indentation.

    Args:
        compose_text: The whole compose file.
        name: The service name, as it appears at two spaces of indent.

    Returns:
        Every line of that service's body, the `name:` line included.

    Raises:
        AssertionError: If no such service is declared.
    """
    lines = compose_text.splitlines()
    start = next((i for i, line in enumerate(lines) if line == f"  {name}:"), None)
    assert start is not None, f"compose.yaml declares no `{name}` service"
    end = next(
        (
            i
            for i, line in enumerate(lines[start + 1 :], start + 1)
            if line.strip() and not line.startswith("   ")
        ),
        len(lines),
    )
    return "\n".join(lines[start:end])


def _documented_section(repo_root: Path) -> str:
    """The runbook section that tells a reader which `.env` to use.

    Args:
        repo_root: The repository root.

    Returns:
        The section's text, from its heading to the next one.

    Raises:
        AssertionError: If the section is no longer there under that heading.
    """
    text = (repo_root / RUNBOOK).read_text(encoding="utf-8")
    start = text.find(SECTION_HEADING)
    assert start != -1, f"{RUNBOOK} has no `{SECTION_HEADING}` section to hold the rule"
    end = text.find("\n## ", start + len(SECTION_HEADING))
    return text[start : end if end != -1 else len(text)]


@pytest.fixture(scope="session")
def substituted(compose_text: str) -> frozenset[str]:
    """Variables Compose substitutes into the bridge service's own definition."""
    return frozenset(SUBSTITUTION.findall(_service_block(compose_text, BRIDGE_SERVICE)))


def test_substituted_variables_are_named_in_the_runbook_section(
    repo_root: Path, substituted: frozenset[str]
) -> None:
    """Every variable Compose substitutes is named where the rule is stated."""
    section = _documented_section(repo_root)
    missing = sorted(name for name in substituted if f"`{name}`" not in section)
    assert not missing, (
        f"{RUNBOOK} `{SECTION_HEADING}` does not name {missing}. Compose substitutes "
        "these into compose.yaml from the `.env` beside the compose file it is given, "
        "so a reader who keeps them in the other `.env` loses the mount silently. "
        "Name each one in that section."
    )


def test_runbook_section_names_no_variable_compose_stopped_substituting(
    repo_root: Path, substituted: frozenset[str]
) -> None:
    """The section lists nothing `compose.yaml` no longer substitutes."""
    section = _documented_section(repo_root)
    listed = {name for name in SUBSTITUTION_CANDIDATES if f"`{name}`" in section}
    stale = sorted(listed - substituted)
    assert not stale, (
        f"{RUNBOOK} `{SECTION_HEADING}` tells a reader to place {stale} in a particular "
        "`.env`, but compose.yaml no longer substitutes them into the bridge service. "
        "Delete them from that section rather than leaving the instruction."
    )
