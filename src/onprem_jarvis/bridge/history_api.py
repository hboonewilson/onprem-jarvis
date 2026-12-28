"""The history API: past sessions and their turns, as JSON, for the page.

Read-only, and only behind the same tailnet-user check as `/ws` (`server`):
the turns are the user's own words and the agent's replies. Two routes:

- `GET /api/sessions`: every session kept, newest first, and which one is
  current.
- `GET /api/sessions/{key}/turns`: one session's turns, in order.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Final, NamedTuple, Protocol

from pydantic import BaseModel, ConfigDict

from onprem_jarvis.bridge.exceptions import HistoryError
from onprem_jarvis.bridge.history import HistoryTurn, SessionSummary
from onprem_jarvis.core.observability import get_logger, log_fields, traced

logger = get_logger(__name__)

API_PREFIX: Final = "/api/"
_SESSIONS: Final = "/api/sessions"
_TURNS_SUFFIX: Final = "/turns"


class ApiAnswer(NamedTuple):
    """An API response: its status and JSON body."""

    status: HTTPStatus
    body: bytes


class HistoryReader(Protocol):
    """The slice of `TurnHistory` the API reads."""

    def sessions(self) -> list[SessionSummary]:
        """Every session kept."""

    def turns(self, session_key: str) -> list[HistoryTurn] | None:
        """One session's turns, or `None` if it is not kept."""


class CurrentSession(Protocol):
    """The slice of `VoiceSessions` the API reads."""

    @property
    def current(self) -> str:
        """The agent session new turns go to."""


class SessionsAnswer(BaseModel):
    """`GET /api/sessions`."""

    model_config = ConfigDict(frozen=True)

    current: str
    sessions: list[SessionSummary]


class TurnsAnswer(BaseModel):
    """`GET /api/sessions/{key}/turns`."""

    model_config = ConfigDict(frozen=True)

    key: str
    turns: list[HistoryTurn]


class _Problem(BaseModel):
    error: str


class HistoryApi:
    """Answers the `/api/` routes from the turn history.

    Args:
        history: The turn history.
        sessions: Which session is current.
    """

    def __init__(self, history: HistoryReader, sessions: CurrentSession) -> None:
        self._history = history
        self._sessions = sessions

    @traced
    def answer(self, path: str) -> ApiAnswer | None:
        """Answer an `/api/` path (already URL-decoded); `None` for any other path."""
        if not path.startswith(API_PREFIX):
            return None
        try:
            return self._route(path)
        except HistoryError as error:
            logger.exception("bridge.history.api.failed", extra=log_fields(path=path))
            return _problem(HTTPStatus.SERVICE_UNAVAILABLE, str(error))

    def _route(self, path: str) -> ApiAnswer:
        if path == _SESSIONS:
            answer = SessionsAnswer(
                current=self._sessions.current, sessions=self._history.sessions()
            )
            return ApiAnswer(HTTPStatus.OK, answer.model_dump_json().encode())
        key = path.removeprefix(f"{_SESSIONS}/").removesuffix(_TURNS_SUFFIX)
        if (
            path.startswith(f"{_SESSIONS}/")
            and path.endswith(_TURNS_SUFFIX)
            and key
            and "/" not in key
        ):
            return self._turns(key)
        return _problem(HTTPStatus.NOT_FOUND, f"No API route {path}.")

    def _turns(self, key: str) -> ApiAnswer:
        turns = self._history.turns(key)
        if turns is None and key == self._sessions.current:
            turns = []  # The current session before its first turn ends.
        if turns is None:
            return _problem(HTTPStatus.NOT_FOUND, "That session is not kept; it may have expired.")
        return ApiAnswer(
            HTTPStatus.OK, TurnsAnswer(key=key, turns=turns).model_dump_json().encode()
        )


def _problem(status: HTTPStatus, message: str) -> ApiAnswer:
    return ApiAnswer(status, _Problem(error=message).model_dump_json().encode())
