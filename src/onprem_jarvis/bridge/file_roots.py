"""The Files tab's folders, and where the Obsidian vault sits among them.

`BRIDGE_FILE_ROOTS` lists the folders the Files tab may show, mounted at the
same paths the agent reads. `BRIDGE_VAULT_ROOT` says which of them (or which
folder inside one) is the Obsidian vault, so the plug-in can turn a note's
vault-relative path into the path the agent opens. Its paths still go through
the Files tab's check (`FileTrees.resolve`), so the vault must lie inside a
root, or nothing from it would reach the agent.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from onprem_jarvis.core.exceptions import ConfigError


def parse_file_roots(raw: str) -> tuple[Path, ...]:
    """Parse comma-separated absolute folder paths, without duplicates.

    Raises:
        ConfigError: A path is relative.
    """
    roots = [Path(os.path.normpath(part.strip())) for part in raw.split(",") if part.strip()]
    if any(not root.is_absolute() for root in roots):
        raise ConfigError("BRIDGE_FILE_ROOTS must list absolute paths, separated by commas.")
    return tuple(dict.fromkeys(roots))


def parse_vault_root(raw: str, roots: Sequence[Path]) -> Path | None:
    """The vault's folder on this machine, or None when unset.

    Args:
        raw: `BRIDGE_VAULT_ROOT`.
        roots: The parsed `BRIDGE_FILE_ROOTS`.

    Raises:
        ConfigError: The path is relative, or outside every Files root.
    """
    if not raw.strip():
        return None
    vault = Path(os.path.normpath(raw.strip()))
    if not vault.is_absolute():
        raise ConfigError("BRIDGE_VAULT_ROOT must be an absolute path.")
    if not any(vault.is_relative_to(root) for root in roots):
        raise ConfigError(
            "BRIDGE_VAULT_ROOT must be one of BRIDGE_FILE_ROOTS or a folder inside one, "
            "or no note could reach the agent."
        )
    return vault
