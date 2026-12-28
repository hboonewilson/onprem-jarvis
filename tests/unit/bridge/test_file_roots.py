"""Tests for the Files tab's roots and the Obsidian vault's place among them."""

from __future__ import annotations

from pathlib import Path

import pytest

from onprem_jarvis.bridge.file_roots import parse_file_roots, parse_vault_root
from onprem_jarvis.core.exceptions import ConfigError

ROOTS = (Path("/data/repos"), Path("/data/vault"))


def test_file_roots_are_absolute_normalized_and_unique() -> None:
    assert parse_file_roots(" /data/repos/ , /data/vault,/data/repos") == ROOTS


def test_a_relative_file_root_is_refused() -> None:
    with pytest.raises(ConfigError, match="BRIDGE_FILE_ROOTS"):
        parse_file_roots("repos")


def test_unset_vault_root_is_none() -> None:
    assert parse_vault_root("  ", ROOTS) is None


def test_a_vault_root_that_is_a_files_root_is_kept_normalized() -> None:
    assert parse_vault_root("/data/vault/", ROOTS) == Path("/data/vault")


def test_a_vault_root_inside_a_files_root_is_kept() -> None:
    assert parse_vault_root("/data/vault/notes", ROOTS) == Path("/data/vault/notes")


def test_a_vault_root_outside_every_files_root_is_refused() -> None:
    """Its paths would all be dropped before reaching the agent."""
    with pytest.raises(ConfigError, match=r"BRIDGE_VAULT_ROOT.*BRIDGE_FILE_ROOTS"):
        parse_vault_root("/data/vaulted", ROOTS)


def test_a_relative_vault_root_is_refused() -> None:
    with pytest.raises(ConfigError, match="BRIDGE_VAULT_ROOT must be an absolute path"):
        parse_vault_root("vault", ROOTS)
