"""Observe complete delivery timing without controlling browser playback."""

from collections.abc import Callable

from onprem_jarvis.core.observability import get_logger, log_fields, traced
from onprem_jarvis.core.startup import StartupShadow, opus_duration

logger = get_logger(__name__)


class DeliveryShadow:
    """Compare startup reserves using a supplied monotonic clock."""

    def __init__(self, clock: Callable[[], float], turn: str) -> None:
        self._turn = turn
        self._count = 0
        self._clock = clock
        self._start = clock()
        self._policies = {
            "reserve_4s": StartupShadow(reserve_s=4),
            "reserve_6s": StartupShadow(reserve_s=6),
            "reserve_8s": StartupShadow(reserve_s=8),
            "predicted_6s": StartupShadow(reserve_s=6, predict=True),
        }

    @traced
    def receive(self, audio: bytes) -> None:
        """Observe bytes only after their send has completed."""
        arrival = self._clock() - self._start
        duration = opus_duration(audio)
        logger.info(
            "bridge.tts.segment.observed",
            extra=log_fields(
                turn=self._turn,
                segment=self._count,
                arrival_ms=round(arrival * 1000),
                duration_ms=round(duration * 1000) if duration is not None else -1,
            ),
        )
        self._count += 1
        for policy in self._policies.values():
            policy.receive(arrival, duration)

    @traced
    def finish(self, turn: str) -> None:
        """Log timing-only outcomes for successfully completed replies."""
        complete = self._clock() - self._start
        for name, policy in self._policies.items():
            logger.info(
                "bridge.tts.startup.shadow",
                extra=log_fields(turn=turn, policy=name, **policy.finish(complete)),
            )
