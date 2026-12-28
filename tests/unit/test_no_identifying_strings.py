"""Nothing in the tracked tree may identify a person, a machine or a network.

This repository is published as a fresh repository whose first commit is this
tree. That makes publication a one-way door: once a tailnet name or a home
directory path is in the public history it cannot be taken back. This test is
the gate a human trusts before pushing that commit.

`denylist_rules.py` holds the rules and explains why they are structural
rather than literal. The literals that have no shape — machine names, account
handles — live in `tests/denylist-local.txt`, which is **gitignored**, so they
stay on the maintainer's machine and never reach the published tree. The
structural rules still run when that file is absent.

The consequence is deliberate and worth stating plainly: **CI is a backstop,
not the whole gate.** The scan that clears a publish must run on a checkout
that has the local pattern file, and the failure output says which rules ran.
See `tests/denylist-local.txt.example` for the format.
"""

from __future__ import annotations

import subprocess
import warnings
from dataclasses import dataclass
from pathlib import Path

import pytest
from denylist_rules import STRUCTURAL_RULES, Rule, parse_local_rules

REPO_ROOT = Path(__file__).resolve().parents[2]
LOCAL_PATTERNS = REPO_ROOT / "tests" / "denylist-local.txt"

#: Files that define the patterns, and files whose bytes are not ours to edit.
EXEMPT_PATHS = frozenset(
    {
        "tests/unit/denylist_rules.py",
        "tests/unit/test_no_identifying_strings.py",
        "tests/denylist-local.txt.example",
        # Generated npm metadata: the addresses in it are upstream maintainers'.
        "clients/obsidian/package-lock.json",
    }
)
#: Extensions that are not text; `git ls-files` lists them all the same.
BINARY_SUFFIXES = frozenset({".ogg", ".wav", ".mp3", ".png", ".jpg", ".jpeg", ".gif", ".ico"})


@dataclass(frozen=True)
class Hit:
    """One matched string, located well enough to go and fix it.

    Args:
        rule: The name of the rule that matched.
        path: Repository-relative path of the file.
        line_number: 1-based line number within that file.
        text: The matched text itself.
    """

    rule: str
    path: str
    line_number: int
    text: str


def _rules() -> tuple[tuple[Rule, ...], bool]:
    """Collect the rules to run.

    Returns:
        The rules, and whether the local pattern file contributed any.
    """
    if not LOCAL_PATTERNS.exists():
        return STRUCTURAL_RULES, False
    local = parse_local_rules(LOCAL_PATTERNS.read_text(encoding="utf-8"))
    return STRUCTURAL_RULES + local, bool(local)


def _tracked_text_files() -> list[str]:
    """List the tracked files worth scanning.

    `git ls-files` is what respects `.gitignore`: an ignored file is not
    tracked, so it never appears, and neither does the local pattern file.

    Returns:
        Repository-relative paths, excluding binaries and exempt files.
    """
    listing = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files"],
        capture_output=True,
        text=True,
        check=True,
    )
    return [
        path
        for path in listing.stdout.splitlines()
        if path not in EXEMPT_PATHS and Path(path).suffix.lower() not in BINARY_SUFFIXES
    ]


def _read_text(path: Path) -> str | None:
    """Read a file as UTF-8 text.

    Args:
        path: Absolute path to the file.

    Returns:
        The text, or None if the file is binary.
    """
    data = path.read_bytes()
    if b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _scan(rules: tuple[Rule, ...]) -> list[Hit]:
    """Run every rule over every tracked text file.

    Args:
        rules: The rules to apply.

    Returns:
        Every hit, sorted by rule, then path, then line number.
    """
    hits: list[Hit] = []
    for relative in _tracked_text_files():
        text = _read_text(REPO_ROOT / relative)
        if text is None:
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            hits += [
                Hit(rule.name, relative, number, match.group(0))
                for rule in rules
                for match in rule.pattern.finditer(line)
                if not rule.permits(match)
            ]
    return sorted(hits, key=lambda hit: (hit.rule, hit.path, hit.line_number))


def _worklist(hits: list[Hit], rules: tuple[Rule, ...], local_loaded: bool) -> str:
    """Render the hits as a worklist someone can work down.

    Args:
        hits: Every hit found.
        rules: The rules that ran, for their hints.
        local_loaded: Whether `tests/denylist-local.txt` contributed rules.

    Returns:
        A multi-line report: one section per rule, one line per hit, each
        line `path:line: matched text`.
    """
    hints = {rule.name: rule.hint for rule in rules}
    files = len({hit.path for hit in hits})
    lines = [f"{len(hits)} identifying string(s) in {files} tracked file(s):"]
    for name in sorted({hit.rule for hit in hits}):
        matching = [hit for hit in hits if hit.rule == name]
        lines.append(f"\n[{name}] {len(matching)} hit(s) -- {hints[name]}")
        lines += [f"  {hit.path}:{hit.line_number}: {hit.text}" for hit in matching]
    if not local_loaded:
        lines.append(
            "\nNote: tests/denylist-local.txt was absent or empty, so only the "
            "structural rules ran. Machine names and account handles are NOT "
            "covered by this run. Before publishing, rerun with that file in "
            "place (see tests/denylist-local.txt.example)."
        )
    return "\n".join(lines)


def _warn_if_partial(local_loaded: bool) -> None:
    """Say out loud that the gate is running on structural rules alone.

    Args:
        local_loaded: Whether `tests/denylist-local.txt` contributed rules.
    """
    if local_loaded:
        return
    warnings.warn(
        "tests/denylist-local.txt is absent, so this gate ran on structural "
        "rules only: the literal machine names, account handles and vault "
        "path were NOT checked. A pass here is a backstop, not the gate. Run "
        "it again on a checkout that has the file before publishing.",
        UserWarning,
        stacklevel=2,
    )


def test_tracked_tree_contains_no_identifying_strings() -> None:
    rules, local_loaded = _rules()
    _warn_if_partial(local_loaded)
    hits = _scan(rules)
    assert not hits, _worklist(hits, rules, local_loaded)


def test_local_denylist_file_is_never_tracked() -> None:
    listing = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "tests/denylist-local.txt"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert not listing.stdout.strip(), (
        "tests/denylist-local.txt is tracked. It holds the literal names this "
        "test exists to keep out of the published tree. Run "
        "`git rm --cached tests/denylist-local.txt` and keep it gitignored."
    )


def test_the_gate_warns_when_it_runs_without_the_local_literals() -> None:
    """A green run must still say the gate was only partial.

    The note about a missing `tests/denylist-local.txt` lived only in the
    assertion message, so it appeared when the gate FAILED and never when it
    passed. Public CI has no such file, so every public run passes a weakened
    gate silently, which reads as proof it is not
    (docs/plans/completed/plan-open-source.md, slice 9).
    """
    _, local_loaded = _rules()
    if local_loaded:
        pytest.skip("this checkout has the local literals, so the gate is whole")
    with pytest.warns(UserWarning, match="denylist-local.txt"):
        _warn_if_partial(local_loaded)
