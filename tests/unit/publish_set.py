"""What ships to the public repository, and what stays in this archive.

Decision 1 of `plan-open-source.md` publishes a fresh repository whose first
commit is this tree. Decision 2 chose what that tree holds. On 2026-12-01 the
user widened it to **almost everything**, after a measurement: source comments
and READMEs cite the plans that produced them, so withholding the plans left
143 references in 114 published files pointing at documents the public tree
would not contain. Those references are the reasons behind the code, which
`AGENTS.md` asks every agent to leave behind. Withholding the plans kept the
code and deleted its explanation.

Every document considered for withholding was read first. All of them pass
`test_no_identifying_strings.py`, which scans the whole tracked tree, so none
names a machine, a tailnet, a home path or an account handle.

One file stays private, and it is the one that could not be anything else:
the publish runbook lists the paths that must not ship.

This module is the single definition. `test_publish_set.py` holds the tree to
it, and section 2.1 of the runbook builds the candidate tree from it, so the
list cannot drift between the gate and the build.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Final

REPO_ROOT: Final = Path(__file__).resolve().parents[2]

#: Repository-relative path prefixes that must not reach the public tree.
#: A prefix, not a glob, so a directory ends with "/" and a file does not.
WITHHELD: Final = ("docs/plans/active/runbook-open-source-publish.md",)

#: The two files that define the list above, and therefore have to name it.
#: A stranger reads the name here and finds no such file, which is correct:
#: these two say what the public tree leaves out. Nothing else may.
DEFINING_FILES: Final = frozenset({"tests/unit/publish_set.py", "tests/unit/test_publish_set.py"})

#: Extensions `git ls-files` reports that hold no readable text.
BINARY_SUFFIXES: Final = frozenset(
    {".ogg", ".wav", ".mp3", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".woff", ".woff2"}
)


def tracked_files() -> list[str]:
    """Every file git tracks, as repository-relative paths.

    Returns:
        The paths, sorted as `git ls-files` sorts them.

    Raises:
        subprocess.CalledProcessError: If this is not a git checkout.
    """
    listed = subprocess.run(
        ["git", "ls-files"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return listed.stdout.splitlines()


def is_withheld(path: str) -> bool:
    """Whether `path` stays in this archive.

    Args:
        path: A repository-relative path.

    Returns:
        True if the path starts with any entry of `WITHHELD`.
    """
    return path.startswith(WITHHELD)


def withheld_files() -> list[str]:
    """The tracked files that stay private."""
    return [path for path in tracked_files() if is_withheld(path)]


def published_files() -> list[str]:
    """The tracked files that reach the public repository."""
    return [path for path in tracked_files() if not is_withheld(path)]


def readable_published_files() -> list[str]:
    """`published_files` without the binaries, so each one can be searched."""
    return [path for path in published_files() if Path(path).suffix not in BINARY_SUFFIXES]


def searchable_published_files() -> list[str]:
    """`readable_published_files` without the two files that define the list."""
    return [path for path in readable_published_files() if path not in DEFINING_FILES]
