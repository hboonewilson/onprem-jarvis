"""Whisper reads 30 s at a time; a longer recording needs long-form decoding.

Without it, transformers refuses anything over 3000 mel frames (30 s) with a
ValueError, which turned every long voice message into `stt_failed`
(2026-10-17: recordings of 49 s and 33 s).
"""

from __future__ import annotations

from onprem_jarvis.speech_worker.transcription import WHISPER_WINDOW_S, long_form_kwargs

RATE = 16_000


def test_a_clip_within_whispers_window_is_decoded_exactly_as_before() -> None:
    assert long_form_kwargs(int(WHISPER_WINDOW_S * RATE), RATE) == {}
    assert long_form_kwargs(2 * RATE, RATE) == {}


def test_a_longer_clip_asks_for_long_form_decoding() -> None:
    assert long_form_kwargs(int(WHISPER_WINDOW_S * RATE) + 1, RATE) == {"return_timestamps": True}
    assert long_form_kwargs(49 * RATE, RATE) == {"return_timestamps": True}


def test_the_window_is_whispers_thirty_seconds() -> None:
    assert WHISPER_WINDOW_S == 30.0
