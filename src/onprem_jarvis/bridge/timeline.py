"""One turn's stage boundaries, logged once as `bridge.turn.timeline`.

The turn-latency work (`docs/plans/completed/plan-turn-latency-part-1.md`) needs
every turn as a single timeline it can join to the browser's `bridge.client.*`
events by `turn` id. Each mark is milliseconds since the turn began, on a
monotonic clock; `started_at` is the wall-clock start, for joining to the
client events' log timestamps. Logging only: nothing reads these back.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from onprem_jarvis.core.correlation import new_id
from onprem_jarvis.core.observability import get_logger, log_fields

logger = get_logger(__name__)


class TurnTimeline:
    """Marks the boundaries of one turn and logs them when it ends.

    Args:
        turn: The turn id.
        mode: `voice` or `text`.
        clock: Monotonic seconds; injectable for tests.
        wall: Epoch seconds, read once at the start.
    """

    def __init__(
        self,
        turn: str,
        mode: str,
        *,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
    ) -> None:
        self.turn = turn
        self.correlation_id = new_id()
        self.mode = mode
        self._clock = clock
        self._started = clock()
        self._started_at = wall()
        self.marks: dict[str, int] = {}
        #: How the turn ended, unless `emit` is told otherwise.
        self.outcome = "ok"
        self._emitted = False

    def mark(self, name: str) -> None:
        """Record that the turn reached `name`; only the first time counts."""
        if not self._emitted and name not in self.marks:
            self.marks[name] = round((self._clock() - self._started) * 1000)

    def emit(self, outcome: str | None = None) -> None:
        """Log the timeline with how the turn ended. Later calls do nothing."""
        if self._emitted:
            return
        self._emitted = True
        offsets = {f"{name}_ms": ms for name, ms in self.marks.items()}
        logger.info(
            "bridge.turn.timeline",
            extra=log_fields(
                turn=self.turn,
                correlation_id=self.correlation_id,
                mode=self.mode,
                outcome=outcome or self.outcome,
                started_at=self._started_at,
                total_ms=round((self._clock() - self._started) * 1000),
                **offsets,
            ),
        )
