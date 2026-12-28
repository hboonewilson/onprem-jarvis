"""Which agent conversation the voice session talks to.

End session moves the bridge to a fresh session key derived from the
configured one, e.g. `agent:main:voice-20261016-120000`. The old conversation
is never touched, so it stays on the gateway under its old key. Rotating keys
needs no `operator.admin`, unlike `sessions.reset`
(docs/plans/completed/plan-ui-overhaul.md).

The current key is saved to a small JSON file so a restart keeps talking to
the same conversation. Shared by every browser connection.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from onprem_jarvis.core.observability import get_logger, log_fields

logger = get_logger(__name__)

STATE_FILE: Final = "voice-session.json"
_STAMP: Final = "%Y%m%d-%H%M%S"


def _now() -> datetime:
    return datetime.now(UTC)


class VoiceSessions:
    """The current voice session key, and a way to start a fresh one.

    Args:
        base: The configured key (`OPENCLAW_SESSION_KEY`); new keys extend it.
        state_path: Where the current key is saved; `None` keeps it in memory.
        clock: Supplies the time a new key is stamped with.
    """

    def __init__(
        self,
        base: str,
        state_path: Path | None,
        *,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._base = base
        self._state_path = state_path
        self._clock = clock
        self._current = self._load() or base
        self._stamped = ""
        self._repeats = 0

    @property
    def current(self) -> str:
        """The key turns are sent to now."""
        return self._current

    def rotate(self) -> str:
        """Move to a fresh conversation and return its key."""
        stamped = f"{self._base}-{self._clock().strftime(_STAMP)}"
        # Two End sessions in one second must still be two conversations.
        self._repeats = self._repeats + 1 if stamped == self._stamped else 1
        self._stamped = stamped
        key = stamped if self._repeats == 1 else f"{stamped}-{self._repeats}"
        self._current = key
        self._save(key)
        logger.info("bridge.voice_session.rotated", extra=log_fields(key=key))
        return key

    def _load(self) -> str | None:
        if self._state_path is None or not self._state_path.is_file():
            return None
        try:
            key = json.loads(self._state_path.read_text(encoding="utf-8")).get("key")
        except (ValueError, AttributeError, OSError):
            key = None
        if not isinstance(key, str) or not key.startswith(f"{self._base}-"):
            logger.warning("bridge.voice_session.state.ignored")
            return None
        return key

    def _save(self, key: str) -> None:
        if self._state_path is None:
            return
        temporary = self._state_path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps({"key": key}), encoding="utf-8")
            temporary.replace(self._state_path)
        except OSError as error:
            logger.warning(
                "bridge.voice_session.save.failed", extra=log_fields(error=type(error).__name__)
            )
