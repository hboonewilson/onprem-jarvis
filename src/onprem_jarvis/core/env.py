"""How every service reads and checks its `.env`, defined once so they cannot drift.

Each service still words its own error, since only it knows the remedy.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

from onprem_jarvis.core.exceptions import ConfigError

#: Template values that mean "not filled in yet". A token still set to one
#: would only fail later, far from the `.env` that caused it.
TOKEN_PLACEHOLDERS: Final = frozenset(
    {"changeme", "change_me", "<token>", "<gateway token>", "todo", "xxx"}
)
#: Long enough for a hostname, short enough to keep log lines bounded.
MAX_CLIENT_NAME_CHARS: Final = 32
#: A machine's short name, as `X-Jarvis-Client` carries it: never whitespace
#: or newlines, so it cannot break a log line.
_CLIENT_NAME_SHAPE: Final = re.compile(rf"\A[A-Za-z0-9._-]{{1,{MAX_CLIENT_NAME_CHARS}}}\Z")


def is_placeholder(value: str) -> bool:
    """True when `value` is a template placeholder, ignoring case and spaces."""
    return value.strip().lower() in TOKEN_PLACEHOLDERS


def is_client_name(value: str) -> bool:
    """True when `value` is 1-32 letters, digits, dots, dashes or underscores."""
    return _CLIENT_NAME_SHAPE.match(value) is not None


def parse_env_file(path: Path) -> dict[str, str]:
    """Read `KEY=value` pairs from a `.env` file.

    Supports blank lines, `#` comments, an optional `export ` prefix, and one
    layer of matching single or double quotes. A missing file yields `{}` so
    plain environment variables work on their own.

    Raises:
        ConfigError: A non-comment line has no `=`.
    """
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.removeprefix("export ").partition("=")
        if not sep:
            raise ConfigError(f"{path} line {number} is not KEY=value. Fix or comment it out.")
        values[key.strip()] = _unquote(value.strip())
    return values


def _unquote(value: str) -> str:
    """Strip one layer of matching quotes."""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value
