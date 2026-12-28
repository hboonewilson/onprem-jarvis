"""`scripts/sync-docs.sh` mirrors `docs/` into an Obsidian vault folder.

The script this replaces was deleted on 2026-11-04 (`9afa46f`) for hardcoding
one machine's vault path, and it synced in both directions from a hand-written
file list. Both faults are tested against here: the destination comes only
from `JARVIS_VAULT_DOCS`, and the mirror is one way, so the repository stays
the single source of truth and a list cannot fall behind the tree.

The script is run as a subprocess against `tmp_path`, never the real vault.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Final

import pytest

SCRIPT: Final = Path(__file__).resolve().parents[2] / "scripts" / "sync-docs.sh"


def _tool_path() -> str:
    """A `PATH` holding the tools the script needs, wherever they live here.

    The environment is replaced rather than inherited, so the script runs
    against a known `HOME`. This used to hard-code `/usr/bin:/bin`, which
    fails on Homebrew, NixOS and any `/usr/local/bin` install although `rsync`
    is present and working -- a confusing failure in the one script a
    contributor is told runs everything.

    Returns:
        A colon-separated `PATH` covering `rsync` and the stock directories.
    """
    found = shutil.which("rsync")
    directories = ["/usr/bin", "/bin"]
    if found:
        parent = str(Path(found).parent)
        if parent not in directories:
            directories.insert(0, parent)
    return ":".join(directories)


def _run(
    docs: Path, vault: Path | None, *args: str, unset: bool = False
) -> subprocess.CompletedProcess[str]:
    """Run the script with `docs` as the source and `vault` as the mirror."""
    env = {"PATH": _tool_path(), "HOME": str(docs.parent), "JARVIS_DOCS_DIR": str(docs)}
    if not unset and vault is not None:
        env["JARVIS_VAULT_DOCS"] = str(vault)
    return subprocess.run(
        ["bash", str(SCRIPT), *args], capture_output=True, text=True, env=env, check=False
    )


@pytest.fixture
def docs(tmp_path: Path) -> Path:
    """A miniature `docs/` tree: one file at the root, one in a subdirectory."""
    root = tmp_path / "docs"
    (root / "plans" / "active").mkdir(parents=True)
    (root / "README.md").write_text("index\n")
    (root / "plans" / "active" / "plan-open-source.md").write_text("the plan\n")
    return root


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    """An existing, empty mirror directory."""
    path = tmp_path / "vault-docs"
    path.mkdir()
    return path


def test_sync_copies_every_document_keeping_the_subtree(docs: Path, vault: Path) -> None:
    result = _run(docs, vault)

    assert result.returncode == 0, result.stderr
    assert (vault / "README.md").read_text() == "index\n"
    assert (vault / "plans" / "active" / "plan-open-source.md").read_text() == "the plan\n"


def test_sync_removes_a_document_that_left_the_repository(docs: Path, vault: Path) -> None:
    stale = vault / "plans" / "active" / "plan-deleted.md"
    stale.parent.mkdir(parents=True)
    stale.write_text("gone from the repo\n")

    _run(docs, vault)

    assert not stale.exists()


def test_sync_leaves_a_readers_own_non_markdown_file_alone(docs: Path, vault: Path) -> None:
    """A mirror lives inside someone's vault; only our own file type is ours."""
    theirs = vault / "my-notes.canvas"
    theirs.write_text("{}\n")

    _run(docs, vault)

    assert theirs.exists()


def test_check_reports_drift_without_writing_anything(docs: Path, vault: Path) -> None:
    result = _run(docs, vault, "--check")

    assert result.returncode == 1
    assert "README.md" in result.stdout
    assert not (vault / "README.md").exists(), "--check must not copy"


def test_check_passes_once_the_mirror_matches(docs: Path, vault: Path) -> None:
    """Timestamps must be copied too, or every later `--check` reports drift."""
    long_ago = 1_600_000_000.0
    for document in docs.rglob("*.md"):
        os.utime(document, (long_ago, long_ago))

    _run(docs, vault)

    result = _run(docs, vault, "--check")

    assert result.returncode == 0, result.stdout


def test_sync_without_the_environment_variable_says_which_one(docs: Path) -> None:
    result = _run(docs, None, unset=True)

    assert result.returncode != 0
    assert "JARVIS_VAULT_DOCS" in result.stderr


def test_sync_refuses_a_missing_destination(docs: Path, tmp_path: Path) -> None:
    result = _run(docs, tmp_path / "nowhere")

    assert result.returncode != 0
    assert "nowhere" in result.stderr


def test_sync_refuses_the_vault_root_itself(docs: Path, vault: Path) -> None:
    """`.obsidian` marks a vault root. Mirroring there would litter the vault."""
    (vault / ".obsidian").mkdir()

    result = _run(docs, vault)

    assert result.returncode != 0
    assert ".obsidian" in result.stderr
