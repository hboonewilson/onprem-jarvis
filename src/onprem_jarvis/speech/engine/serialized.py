"""One GPU, one operation at a time: the engine the HTTP layer actually uses."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator

from onprem_jarvis.core.observability import traced
from onprem_jarvis.speech.engine.base import Segment, Synthesizer, Transcriber
from onprem_jarvis.speech.gpu_lock import GpuLock


class SerializedSpeechEngine:
    """Runs each transcription or synthesis while holding the GPU lock.

    Concurrent HTTP requests therefore queue here, one model on the card at a
    time, instead of exhausting 8 GB of VRAM.

    Args:
        transcriber: Speech-to-text backend.
        synthesizer: Text-to-speech backend.
        gpu_lock: Admits one GPU operation at a time.
    """

    def __init__(
        self, transcriber: Transcriber, synthesizer: Synthesizer, gpu_lock: GpuLock
    ) -> None:
        self._transcriber = transcriber
        self._synthesizer = synthesizer
        self._gpu_lock = gpu_lock

    @traced
    def transcribe(self, audio: bytes, mime: str) -> str:
        """Transcribe `audio` while holding the GPU.

        Raises:
            GpuBusyError: If the GPU stays busy past the wait budget.
        """
        with self._gpu_lock.hold("transcribe"):
            return self._transcriber.transcribe(audio, mime)

    @traced
    def synthesize(
        self, text: str, voice: str, cancel: threading.Event | None = None
    ) -> Iterator[bytes]:
        """Synthesize `text` while holding the GPU.

        The synthesizer's output is drained before the lock is released, so a
        lazy generator cannot do its GPU work after the lock is gone.

        Raises:
            GpuBusyError: If the GPU stays busy past the wait budget.
        """
        with self._gpu_lock.hold("synthesize"):
            chunks = list(self._synthesizer.synthesize(text, voice, cancel))
        return iter(chunks)

    @traced
    def synthesize_segments(
        self,
        text: str,
        voice: str,
        on_segment: Callable[[Segment], None],
        cancel: threading.Event | None = None,
    ) -> None:
        """Synthesize `text` while holding the GPU, then deliver it as one segment.

        The reference renderer writes one file, so there is nothing to stream;
        delivery happens after the lock is released.

        Raises:
            GpuBusyError: If the GPU stays busy past the wait budget.
        """
        on_segment(Segment(b"".join(self.synthesize(text, voice, cancel)), text))
