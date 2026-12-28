"""The turn history: each session's finished turns, text only, for a few days.

Sessions outlive the tab: the transcript and the past-sessions list are read
from here (`history_api`), so they show the same on the phone and the laptop
(docs/plans/completed/plan-persistent-turns.md, slice 3). A turn is saved from
its record, as redacted and sent to the page. No audio is stored. The agent's
own conversation stays on the gateway; deleting from here never touches it.
"""

from __future__ import annotations

import asyncio
import contextlib
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from onprem_jarvis.bridge.exceptions import HistoryError
from onprem_jarvis.core.observability import get_logger, log_fields, traced
from onprem_jarvis.protocol import AttachmentInfo, TurnContextPayload, TurnRecordPayload

logger = get_logger(__name__)

HISTORY_FILE: Final = "history.sqlite3"
#: Sessions unused this long are deleted (the user's choice, 2026-10-17).
RETENTION: Final = timedelta(days=5)
SWEEP_EVERY_S: Final = 3600.0
#: A turn that ended with its reply; otherwise its error code, or this.
ANSWERED: Final = "answered"
INTERRUPTED: Final = "interrupted"
_SCHEMA: Final = """
CREATE TABLE IF NOT EXISTS sessions (
    key TEXT PRIMARY KEY, started_at TEXT NOT NULL, last_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS turns (
    id TEXT PRIMARY KEY, session_key TEXT NOT NULL, at TEXT NOT NULL, heard TEXT NOT NULL,
    context TEXT NOT NULL, reply TEXT, outcome TEXT NOT NULL,
    attachments TEXT NOT NULL DEFAULT '[]');
CREATE INDEX IF NOT EXISTS turns_by_session ON turns (session_key, at);
"""

#: Added after the first release, so an existing database needs it bolted on.
_ADD_ATTACHMENTS: Final = "ALTER TABLE turns ADD COLUMN attachments TEXT NOT NULL DEFAULT '[]'"


#: Reading and writing the names column.
_ATTACHMENTS: Final = TypeAdapter(list[AttachmentInfo])


def _dump_attachments(attachments: list[AttachmentInfo]) -> str:
    """`attachments` as the JSON kept in the turns table."""
    return _ATTACHMENTS.dump_json(attachments).decode()


class SessionSummary(BaseModel):
    """One session, for the past-sessions list."""

    model_config = ConfigDict(frozen=True)

    key: str
    started_at: datetime
    last_at: datetime
    turns: int
    title: str


class HistoryTurn(BaseModel):
    """One finished turn, as the transcript shows it."""

    model_config = ConfigDict(frozen=True)

    turn: str
    at: datetime
    heard: str
    context: TurnContextPayload
    reply: str | None
    outcome: str
    #: What this turn's uploads were called. `context.attachments` holds their
    #: ids, and the files are deleted when the session ends, so a reopened
    #: session could otherwise only draw an id on the chip.
    attachments: list[AttachmentInfo] = Field(default_factory=list)


class TurnHistory:
    """Sessions and their turns in SQLite.

    Args:
        connection: An open SQLite connection; the schema is created on it.
        now: The current time, timezone-aware.
    """

    def __init__(self, connection: sqlite3.Connection, *, now: Callable[[], datetime]) -> None:
        self._db = connection
        self._now = now
        with self._failing("open"):
            self._db.executescript(_SCHEMA)
            self._migrate()

    def _migrate(self) -> None:
        """Bring a database written by an older bridge up to this schema."""
        columns = {row[1] for row in self._db.execute("PRAGMA table_info(turns)")}
        if "attachments" not in columns:
            self._db.execute(_ADD_ATTACHMENTS)
            logger.info("bridge.history.migrated", extra=log_fields(column="attachments"))

    @classmethod
    def open(cls, path: Path, *, now: Callable[[], datetime]) -> TurnHistory:
        """Open (or create) the history at `path`, readable by its owner only.

        Raises:
            HistoryError: The file cannot be created or read.
        """
        try:
            path.touch(mode=0o600, exist_ok=True)
            path.chmod(0o600)
            connection = sqlite3.connect(path)
        except (OSError, sqlite3.Error) as error:
            raise HistoryError(
                f"Cannot open the turn history at {path}: {error}. "
                "Check that BRIDGE_STATE_DIR exists and this process can write to it."
            ) from error
        return cls(connection, now=now)

    @traced
    def save(self, session_key: str, record: TurnRecordPayload) -> None:
        """Save `record`'s turn in `session_key`, or update it; when it happened is kept.

        A turn nothing was heard for (a recording cut off) is not saved.

        Raises:
            HistoryError: The database failed.
        """
        if record.heard is None:
            return
        now = self._now().isoformat()
        with self._failing("save"), self._db:
            self._db.execute(
                "INSERT INTO sessions VALUES (?, ?, ?) "
                "ON CONFLICT (key) DO UPDATE SET last_at = excluded.last_at",
                (session_key, now, now),
            )
            self._db.execute(
                "INSERT INTO turns VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET "
                "heard = excluded.heard, context = excluded.context, "
                "reply = excluded.reply, outcome = excluded.outcome, "
                "attachments = excluded.attachments",
                (
                    record.turn,
                    session_key,
                    now,
                    record.heard,
                    record.context.model_dump_json(),
                    record.reply,
                    _outcome(record),
                    _dump_attachments(record.attachments),
                ),
            )

    @traced
    def sessions(self) -> list[SessionSummary]:
        """Every session kept, the most recently used first."""
        with self._failing("list sessions"):
            rows = self._db.execute(
                "SELECT s.key, s.started_at, s.last_at, COUNT(t.id), "
                "(SELECT heard FROM turns WHERE session_key = s.key ORDER BY at, rowid LIMIT 1) "
                "FROM sessions s LEFT JOIN turns t ON t.session_key = s.key "
                "GROUP BY s.key ORDER BY s.last_at DESC"
            ).fetchall()
        return [
            SessionSummary(key=k, started_at=s, last_at=last, turns=n, title=title or "")
            for k, s, last, n, title in rows
        ]

    @traced
    def turns(self, session_key: str) -> list[HistoryTurn] | None:
        """`session_key`'s turns in the order they happened; `None` if it is not kept."""
        with self._failing("read turns"):
            known = self._db.execute("SELECT 1 FROM sessions WHERE key = ?", (session_key,))
            if known.fetchone() is None:
                return None
            rows = self._db.execute(
                "SELECT id, at, heard, context, reply, outcome, attachments FROM turns "
                "WHERE session_key = ? ORDER BY at, rowid",
                (session_key,),
            ).fetchall()
        return [
            HistoryTurn(
                turn=turn,
                at=at,
                heard=heard,
                context=TurnContextPayload.model_validate_json(context),
                reply=reply,
                outcome=outcome,
                attachments=_ATTACHMENTS.validate_json(attachments),
            )
            for turn, at, heard, context, reply, outcome, attachments in rows
        ]

    @traced
    def sweep(self, max_idle: timedelta) -> int:
        """Delete sessions unused for longer than `max_idle`, with their turns.

        Returns:
            How many sessions were deleted.
        """
        cutoff = (self._now() - max_idle).isoformat()
        with self._failing("sweep"), self._db:
            old = "SELECT key FROM sessions WHERE last_at < ?"
            self._db.execute(f"DELETE FROM turns WHERE session_key IN ({old})", (cutoff,))
            deleted = self._db.execute("DELETE FROM sessions WHERE last_at < ?", (cutoff,)).rowcount
        logger.info("bridge.history.swept", extra=log_fields(sessions=deleted))
        return deleted

    @contextmanager
    def _failing(self, operation: str) -> Iterator[None]:
        try:
            yield
        except sqlite3.Error as error:
            raise HistoryError(
                f"The turn history could not {operation}: {error}. "
                "The turn itself is unaffected; check the disk under BRIDGE_STATE_DIR."
            ) from error


def _outcome(record: TurnRecordPayload) -> str:
    # The text is the authoritative answer: speech cut short still answered.
    if record.answered:
        return ANSWERED
    if record.error is not None:
        return record.error.code
    return INTERRUPTED


async def sweep_until_stopped(
    history: TurnHistory,
    stop: asyncio.Event,
    *,
    max_idle: timedelta = RETENTION,
    every_s: float = SWEEP_EVERY_S,
) -> None:
    """Sweep at once, then every `every_s`, until `stop` is set.

    A failed sweep is logged and tried again next time; the bridge serves on.
    """
    while not stop.is_set():
        try:
            history.sweep(max_idle)
        except HistoryError:
            logger.exception("bridge.history.sweep.failed")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=every_s)
