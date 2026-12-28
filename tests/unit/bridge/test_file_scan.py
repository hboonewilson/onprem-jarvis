"""The Files tab's light tree: names and kinds under a root, never contents.

Hidden: dotfiles, dot-folders (`.git`, `.env`, `.obsidian`), dependency and
build folders, and symlinks, which could lead outside the root
(docs/plans/completed/plan-context-tray.md).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from onprem_jarvis.bridge.file_scan import is_hidden, scan, tree_hash


def make(root: Path, *paths: str) -> None:
    for path in paths:
        target = root / path
        if path.endswith("/"):
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("x")


def test_scan_lists_folders_and_files_by_relative_path(tmp_path: Path) -> None:
    make(tmp_path, "notes/ideas.md", "notes/2026/", "README.md")

    assert scan(tmp_path) == {
        "README.md": "file",
        "notes": "dir",
        "notes/2026": "dir",
        "notes/ideas.md": "file",
    }


@pytest.mark.parametrize(
    "hidden",
    [
        ".env",
        ".env.local",
        ".git/config",
        ".obsidian/app.json",
        "node_modules/x/index.js",
        ".venv/bin/python",
        "__pycache__/a.pyc",
        "dist/app.js",
        "build/out.o",
        ".mypy_cache/x",
    ],
)
def test_scan_never_lists_secrets_dependencies_or_build_output(tmp_path: Path, hidden: str) -> None:
    make(tmp_path, hidden, "kept.md")

    assert scan(tmp_path) == {"kept.md": "file"}


def test_scan_skips_symlinks_so_nothing_outside_the_root_appears(tmp_path: Path) -> None:
    root, outside = tmp_path / "root", tmp_path / "outside"
    make(outside, "secret.txt")
    make(root, "kept.md")
    (root / "escape").symlink_to(outside)
    (root / "link.md").symlink_to(outside / "secret.txt")

    assert scan(root) == {"kept.md": "file"}


def test_scan_stops_at_the_limit(tmp_path: Path) -> None:
    make(tmp_path, *(f"f{i}.md" for i in range(10)))

    assert len(scan(tmp_path, limit=4)) == 4


def test_scan_of_a_missing_root_is_empty(tmp_path: Path) -> None:
    assert scan(tmp_path / "gone") == {}


def test_tree_hash_is_sha256_of_sorted_path_nul_kind_lines() -> None:
    """The browser computes the same (`web/core/files.js`); this pins the format."""
    entries = {"b.md": "file", "a": "dir"}
    expected = hashlib.sha256(b"a\x00dir\nb.md\x00file\n").hexdigest()

    assert tree_hash(entries) == expected


def test_tree_hash_sorts_by_code_point() -> None:
    # UTF-16 order would put the astral emoji before U+FF5E; code points do not.
    entries = {"\uff5e.md": "file", "\U0001f600.md": "file"}
    lines = "\uff5e.md\x00file\n\U0001f600.md\x00file\n"

    assert tree_hash(entries) == hashlib.sha256(lines.encode()).hexdigest()


@pytest.mark.parametrize(
    ("path", "hidden"),
    [("notes/a.md", False), ("notes/.git/x", True), ("node_modules/a", True), (".env", True)],
)
def test_is_hidden_looks_at_every_part(path: str, hidden: bool) -> None:
    assert is_hidden(path) is hidden
