"""Small parsers shared by the bridge's config modules (`config`, `config_agents`)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from onprem_jarvis.core.exceptions import ConfigError

HTTP_SCHEMES: Final = frozenset({"http", "https"})


def required(env: Mapping[str, str], key: str) -> str:
    """Return a non-blank value or fail naming the variable."""
    value = env.get(key, "").strip()
    if not value:
        raise ConfigError(
            f"{key} is not set. Add it to the bridge's .env and restart. That is "
            "`.env` at the repository root for a quickstart install, or "
            "`deploy/bridge/.env` if this host has one; `.env.example` at the "
            "root documents every variable."
        )
    return value
