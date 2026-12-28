"""The interfaces the HTTP layer depends on.

Kept separate so any backend that can turn audio into text, or text into
Ogg/Opus, can replace the reference-script engines without touching `api`.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Segment:
    """One spoken unit of a reply, about a sentence.

    Attributes:
        audio: A complete mono 48 kHz Ogg/Opus file.
        text: What it says, as shaped for speech; shown as a caption.
    """

    audio: bytes
    text: str


class Transcriber(Protocol):
    """Turns recorded speech into text."""

    def transcribe(self, audio: bytes, mime: str) -> str:
        """Transcribe `audio`, whose container is described by `mime`."""


class Synthesizer(Protocol):
    """Turns text into mono 48 kHz Ogg/Opus speech."""

    def synthesize(
        self, text: str, voice: str, cancel: threading.Event | None = None
    ) -> Iterator[bytes]:
        """Speak `text` with speaker `voice`, yielding Ogg/Opus bytes.

        `cancel`, once set, asks the engine to stop early and raise
        `SpeechCancelledError`. An engine that cannot stop may ignore it.
        """


class SegmentSynthesizer(Protocol):
    """Turns text into speech one segment at a time: each a complete Ogg/Opus file and its text."""

    def synthesize_segments(
        self,
        text: str,
        voice: str,
        on_segment: Callable[[Segment], None],
        cancel: threading.Event | None = None,
    ) -> None:
        """Speak `text` with speaker `voice`, passing each segment to `on_segment` in order.

        A segment is delivered as soon as it exists, so the first can play
        while the rest render. `cancel` behaves as for `synthesize`.
        """


class SpeechEngine(Transcriber, Synthesizer, SegmentSynthesizer, Protocol):
    """Both directions, as the spec's interface describes the service."""
