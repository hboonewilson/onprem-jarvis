"""The latest reply's spoken sentences, kept so a page can play them again.

A reply finished while you were away is shown with a play button; pressing it
asks the bridge to resend the sentences (`turn_speech.replay_reply`), through
the same reply-audio path a live reply takes
(docs/plans/completed/plan-persistent-turns.md). Only the latest reply is
kept, in memory: the next turn replaces it, End session clears it, and a
bridge restart loses it.
"""

from __future__ import annotations

from typing import Final

from onprem_jarvis.bridge.turn_ports import SpeechSegment
from onprem_jarvis.core.observability import get_logger, log_fields

logger = get_logger(__name__)

#: Far above any reply so far (a minute of speech is about 0.5 MB of Opus).
MAX_KEPT_BYTES: Final = 20 * 1024 * 1024


class LastReply:
    """Keeps one turn's spoken sentences: each caption with its audio.

    Args:
        max_bytes: The most audio kept; a reply over it is let go whole, as
            half a reply is not worth replaying.
    """

    def __init__(self, *, max_bytes: int = MAX_KEPT_BYTES) -> None:
        self._max_bytes = max_bytes
        self._turn: str | None = None
        self._captions: dict[int, str] = {}
        self._audio: list[bytes] = []
        self._bytes = 0

    def begin(self, turn: str) -> None:
        """Keep `turn`'s sentences from now on, forgetting the last reply."""
        self.clear()
        self._turn = turn

    def clear(self) -> None:
        """Forget the reply."""
        self._turn = None
        self._captions, self._audio, self._bytes = {}, [], 0

    def caption(self, turn: str, segment: int, text: str) -> None:
        """Note what sentence `segment` of `turn` says, before its audio."""
        if turn == self._turn:
            self._captions[segment] = text

    def keep(self, turn: str, audio: bytes) -> None:
        """Keep the next sentence's audio, a whole Ogg file."""
        if turn != self._turn:
            return
        if self._bytes + len(audio) > self._max_bytes:
            logger.warning(
                "bridge.reply.audio.dropped",
                extra=log_fields(turn=turn, kept_bytes=self._bytes, max_bytes=self._max_bytes),
            )
            self.clear()
            return
        self._audio.append(audio)
        self._bytes += len(audio)

    def segments(self, turn: str) -> list[SpeechSegment]:
        """`turn`'s sentences, in order; none if it is not the reply kept."""
        if turn != self._turn:
            return []
        return [
            SpeechSegment(text=self._captions.get(index, ""), audio=audio)
            for index, audio in enumerate(self._audio)
        ]
