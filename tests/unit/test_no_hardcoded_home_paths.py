"""No tracked source file may hardcode an absolute home directory.

This project is destined to be open source. An absolute `/home/<user>/...` in
the source both publishes whoever wrote it and breaks for everyone else, since
their install is somewhere else. Paths belong in configuration, derived from
`$HOME` or passed in.

`reference/` is exempt: it is a byte-identical vendored copy of the live speech
scripts, kept diffable against its source of truth, and is never edited here.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
#: Any absolute path under a home directory, whoever the user is.
HOME_PATH = re.compile(r"/home/[A-Za-z0-9._-]+/")
#: Source that must stay portable. Docs and runbooks legitimately show real
#: paths an operator will type; they are checked separately by review.
SOURCE_SUFFIXES = frozenset({".py", ".js", ".mjs", ".sh", ".service", ".yaml", ".toml"})
EXEMPT_PREFIXES = ("reference/",)
#: Fixture data, not configuration: `text_prep` must strip spoken file paths,
#: so a path-shaped string is the input under test. It names no real user.
EXEMPT_FILES = frozenset({"tests/unit/core/test_text_prep.py"})


def _tracked_source_files() -> list[str]:
    listing = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files"],
        capture_output=True,
        text=True,
        check=True,
    )
    return [
        path
        for path in listing.stdout.splitlines()
        if Path(path).suffix in SOURCE_SUFFIXES
        and not path.startswith(EXEMPT_PREFIXES)
        and path not in EXEMPT_FILES
    ]


def test_no_tracked_source_file_hardcodes_a_home_directory() -> None:
    offenders: dict[str, list[str]] = {}
    for path in _tracked_source_files():
        text = (REPO_ROOT / path).read_text(encoding="utf-8", errors="replace")
        hits = sorted({match.group(0) for match in HOME_PATH.finditer(text)})
        if hits:
            offenders[path] = hits
    assert not offenders, (
        "These tracked source files hardcode an absolute home directory: "
        f"{offenders}. Derive the path from Path.home()/$HOME, or take it from "
        "configuration. See tests/unit/test_no_hardcoded_home_paths.py."
    )
