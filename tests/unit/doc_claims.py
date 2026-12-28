"""Claims a document makes about the tree, extracted so tests can check them.

A document is one of two things, and the difference decides what may be
checked. `plan-open-source.md` decision 2 (revised 2026-12-01) separates them:

- An **instruction** must be true now. A reader follows it. `README.md`, the
  runbooks, `AGENTS.md` and the design documents are instructions.
- A **record** was true on its date and says so. It is the reason behind code
  that shipped. Plans, findings, reviews and user tests are records.

So a record may name a file that has since been renamed or deleted — saying
that a thing was deleted is what a record is for. An instruction may not: a
2026-12-01 measurement found `src/jarvis/` in `deploy/GPU-HOST-SETUP.md`,
eight months after the rename, in a document a stranger runs.

Why this is a test and not a review: of 29,669 AI-written pull requests,
63.2% changed code and no documentation (arXiv 2610.27381), and agents follow
a stale instruction even with the correct code in front of them, without ever
repairing the file (arXiv 2611.09802). Reading cannot keep up with that. A
deterministic check can.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pytest

REPO_ROOT: Final = Path(__file__).resolve().parents[2]

#: Path prefixes whose documents are records: true as of their own date.
RECORD_PREFIXES: Final = (
    "docs/plans/",
    "docs/onprem-jarvis/findings-",
    "docs/onprem-jarvis/usertest-",
    "docs/onprem-jarvis/review-",
    "docs/onprem-jarvis/research-",
    "docs/onprem-jarvis/live-tts-validation-",
    "docs/onprem-jarvis/speech-routing-layer",
    "docs/onprem-jarvis/tts-lifecycle-",
    "docs/onprem-jarvis/design-tts-startup-shadow.md",
)

#: A backticked string that looks like a path but names something else.
NOT_A_PATH: Final = re.compile(
    r"""^(
        (audio|video|image|text|application|multipart)/   # media types
      | (ios|android|macos|windows|linux|obsidian)/       # os/host identities
      | (Qwen|openai|hf|huggingface)/                     # model repositories
      | (feat|fix|main|measure|refactor|speech-routing)[/-]  # branch names
    )""",
    re.VERBOSE,
)

#: Paths an instruction may name although the tree cannot hold them, with the
#: reason each one is absent. A reader meets these; git never will.
#:
#: Each key is a **whole path**, or a directory whose contents are all
#: excused when it ends in `/`. It is never a fragment: `test_doc_paths.py`
#: once matched these as substrings, so `.env` excused
#: `deploy/bridge/bridge.env.example` and the gate could not fail on the four
#: dead pointers it was written for. Add the real path, not a name inside it.
ABSENT_BY_DESIGN: Final = {
    "runs/": "run outputs, gitignored and produced by the scripts themselves",
    ".env": "written by the operator from the example beside it, and gitignored",
    "deploy/bridge/.env": "the pre-2026-11 env location an upgraded checkout keeps",
    "tests/denylist-local.txt": "gitignored by design, so the literals stay local",
    "node_modules": "installed by npm, never committed",
    "tests/browser/node_modules": "installed by npm, never committed",
    "clients/obsidian/node_modules": "installed by npm, never committed",
    "dist/": "a build output of the plug-in's package step",
    "clients/obsidian/dist/": "a build output of the plug-in's package step",
    "clients/obsidian/main.js": "the plug-in's bundled output, built by esbuild",
    ".cache/": "the reader's own home directory",
    ".obsidian/": "the reader's own vault",
    "Obsidian/your-vault/": "an example path in the reader's vault",
    "artifacts/": "written by the benchmark on the GPU host",
    "../../etc/passwd": "a path-traversal example, which must not resolve",
}

#: Every test that holds a document to the tree. This is the one definition:
#: `test_doc_gates.py` asserts each file exists, that no gate importing this
#: module is missing from the list, and that `AGENTS.md` names all of them.
#:
#: These used to be numbered in their own docstrings. Nothing maintained the
#: numbers, so two gates were both "Gate 5" and two were both "Gate 6", while
#: `AGENTS.md` said there were five of them and its checklist ran five --
#: omitting the two a new event or a new protocol field trips.
DOC_GATES: Final = (
    "tests/unit/test_doc_gates.py",
    "tests/unit/test_doc_paths.py",
    "tests/unit/test_doc_names.py",
    "tests/unit/test_doc_versions.py",
    "tests/unit/test_doc_records.py",
    "tests/unit/test_doc_events.py",
    "tests/unit/test_doc_index.py",
    "tests/unit/test_doc_links.py",
    "tests/unit/test_doc_protocol_fields.py",
    "tests/unit/test_plan_pointers.py",
    "tests/unit/test_script_paths.py",
    "tests/unit/test_architecture_doc.py",
    "tests/unit/test_file_sizes.py",
    "tests/unit/deploy/test_env_example.py",
    "tests/unit/deploy/test_substitution_docs.py",
)

#: Extensions `git ls-files` lists that hold no readable text.
BINARY_SUFFIXES: Final = frozenset({".ogg", ".wav", ".mp3", ".png", ".jpg", ".ico"})


@dataclass(frozen=True)
class Claim:
    """One backticked string in one document, located well enough to fix.

    Args:
        document: Repository-relative path of the document.
        line_number: 1-based line number within it.
        text: The backticked string, without the backticks.
    """

    document: str
    line_number: int
    text: str

    def __str__(self) -> str:
        return f"{self.document}:{self.line_number}  {self.text}"


def tracked_files() -> list[str]:
    """Every file git tracks, as repository-relative paths.

    Every gate needs this, so a tree without git cannot run any of them. It
    skips with the reason rather than raising: a contributor who downloaded a
    release archive instead of cloning used to get a `CalledProcessError` from
    a helper, with nothing saying `git` was the missing piece.

    Returns:
        Repository-relative paths, newest listing each call.
    """
    if shutil.which("git") is None:
        pytest.skip("the documentation gates read `git ls-files`, and git is not installed")
    listed = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=False
    )
    if listed.returncode != 0:
        pytest.skip(
            "the documentation gates read `git ls-files`, and this tree is not a git "
            "repository (a release archive rather than a clone)"
        )
    return listed.stdout.splitlines()


def is_record(document: str) -> bool:
    """Whether `document` is a record rather than an instruction."""
    return document.startswith(RECORD_PREFIXES)


def documents(*, records: bool) -> list[str]:
    """Tracked Markdown files, either the records or the instructions.

    Args:
        records: True for the records, False for the instructions.

    Returns:
        Repository-relative paths, in `git ls-files` order.
    """
    return [path for path in tracked_files() if path.endswith(".md") and is_record(path) is records]


def lines(document: str) -> list[str]:
    """The document's lines, without their endings."""
    return (REPO_ROOT / document).read_text().splitlines()


def backticked(document: str, pattern: re.Pattern[str]) -> list[Claim]:
    """Every match of `pattern` inside backticks in `document`.

    Args:
        document: Repository-relative path.
        pattern: A pattern with one group, applied to each line.

    Returns:
        One `Claim` per match, in reading order.
    """
    return [
        Claim(document, number, found)
        for number, line in enumerate(lines(document), 1)
        for found in pattern.findall(line)
    ]
