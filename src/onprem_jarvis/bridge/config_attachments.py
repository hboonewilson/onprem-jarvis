"""Where uploaded files go, and how large they may be.

Separate from `config` for the same reason `config_agents` and
`config_speech` are: one subject per module, parsed at the edge into the
typed `AttachmentLimits` the store already takes.

`BRIDGE_ATTACHMENT_ROOT` unset means this bridge has no store, declares no
attachment capability, and its clients offer no paperclip — the same shape
`BRIDGE_FILE_ROOTS` uses to turn the Files tab off.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from onprem_jarvis.bridge.attachment_limits import (
    DEFAULT_MAX_BYTES,
    DEFAULT_MAX_STORE_BYTES,
    DEFAULT_MAX_TURN_BYTES,
    AttachmentLimits,
)
from onprem_jarvis.core.exceptions import ConfigError


def parse_attachment_root(raw: str) -> Path | None:
    """The folder uploads go in, or None when there is none.

    Args:
        raw: `BRIDGE_ATTACHMENT_ROOT`.

    Raises:
        ConfigError: The path is relative. The agent opens an attachment by
            path, so a path relative to whoever started the bridge is a file
            the agent will not find.
    """
    if not raw.strip():
        return None
    root = Path(os.path.normpath(raw.strip()))
    if not root.is_absolute():
        raise ConfigError(
            "BRIDGE_ATTACHMENT_ROOT must be an absolute path, and must be readable by the "
            "agent at that same path."
        )
    return root


def parse_attachment_limits(env: Mapping[str, str]) -> AttachmentLimits:
    """The store's limits from the environment, each with its default.

    Args:
        env: Variable names to values.

    Returns:
        The limits, checked against each other.

    Raises:
        ConfigError: A value is not a positive whole number of bytes, or the
            limits contradict one another.
    """
    limits = AttachmentLimits(
        max_bytes=_bytes(env, "BRIDGE_MAX_ATTACHMENT_BYTES", DEFAULT_MAX_BYTES),
        max_turn_bytes=_bytes(env, "BRIDGE_MAX_TURN_ATTACHMENT_BYTES", DEFAULT_MAX_TURN_BYTES),
        max_store_bytes=_bytes(env, "BRIDGE_MAX_ATTACHMENT_STORE_BYTES", DEFAULT_MAX_STORE_BYTES),
    )
    # One file that passes the per-file check and then fails the per-turn one
    # is a file the user can upload and never send.
    if limits.max_turn_bytes < limits.max_bytes:
        raise ConfigError(
            f"BRIDGE_MAX_TURN_ATTACHMENT_BYTES ({limits.max_turn_bytes}) is below "
            f"BRIDGE_MAX_ATTACHMENT_BYTES ({limits.max_bytes}), so one file of the allowed "
            f"size could be uploaded and never sent. Raise it to at least the file limit."
        )
    if limits.max_store_bytes < limits.max_bytes:
        raise ConfigError(
            f"BRIDGE_MAX_ATTACHMENT_STORE_BYTES ({limits.max_store_bytes}) is below "
            f"BRIDGE_MAX_ATTACHMENT_BYTES ({limits.max_bytes}), so one file of the allowed "
            f"size would never fit. Raise it to at least the file limit."
        )
    return limits


def _bytes(env: Mapping[str, str], key: str, default: int) -> int:
    """A positive whole number of bytes, or the default when unset.

    A value that could not be read is an error rather than a fallback: a
    limit the operator believes is in force and is not is worse than a bridge
    that refuses to start.
    """
    raw = env.get(key, "").strip()
    if not raw:
        return default
    if not raw.isdigit() or int(raw) <= 0:
        raise ConfigError(
            f"{key} must be a positive whole number of bytes, e.g. 26214400 for 25 MiB."
        )
    return int(raw)
