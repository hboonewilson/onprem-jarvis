"""Tests for reassembling a recording from out-of-order audio chunks."""

from __future__ import annotations

import pytest

from onprem_jarvis.bridge.audio_buffer import AudioBuffer, AudioTooLargeError
from onprem_jarvis.core.exceptions import ProtocolError
from onprem_jarvis.protocol import AudioHeader

TURN = "t-1"


def header(seq: int, *, final: bool = False, mime: str | None = "audio/webm") -> AudioHeader:
    return AudioHeader(turn=TURN, seq=seq, final=final, mime=mime)


def test_add_in_order_completes_on_final() -> None:
    buffer = AudioBuffer(TURN)

    buffer.add(header(0), b"ab")
    before_final = buffer.complete
    buffer.add(header(1, final=True), b"cd")

    assert (before_final, buffer.complete) == (False, True)
    assert buffer.audio() == b"abcd"
    assert buffer.mime == "audio/webm"


def test_add_out_of_order_orders_by_seq() -> None:
    buffer = AudioBuffer(TURN)

    buffer.add(header(2, final=True), b"C")
    buffer.add(header(0), b"A")
    with_gap = buffer.complete
    buffer.add(header(1), b"B")

    assert with_gap is False
    assert buffer.audio() == b"ABC"


def test_add_duplicate_seq_keeps_first() -> None:
    buffer = AudioBuffer(TURN)
    buffer.add(header(0), b"A")
    buffer.add(header(0), b"X")
    buffer.add(header(1, final=True), b"B")

    assert buffer.audio() == b"AB"


def test_add_mime_from_first_chunk_that_reports_one() -> None:
    buffer = AudioBuffer(TURN)
    buffer.add(header(0, mime=None), b"A")
    buffer.add(header(1, final=True, mime="audio/mp4"), b"B")

    assert buffer.mime == "audio/mp4"


def test_mime_defaults_when_browser_reports_none() -> None:
    buffer = AudioBuffer(TURN)
    buffer.add(header(0, final=True, mime=None), b"A")

    assert buffer.mime == "application/octet-stream"


def test_add_wrong_turn_raises_protocol_error() -> None:
    with pytest.raises(ProtocolError, match="t-2"):
        AudioBuffer(TURN).add(AudioHeader(turn="t-2", seq=0), b"A")


def test_add_past_final_seq_raises_protocol_error() -> None:
    buffer = AudioBuffer(TURN)
    buffer.add(header(1, final=True), b"A")

    with pytest.raises(ProtocolError, match="after the final"):
        buffer.add(header(2), b"B")


def test_add_over_size_cap_raises() -> None:
    buffer = AudioBuffer(TURN, max_bytes=3)
    buffer.add(header(0), b"AB")

    with pytest.raises(AudioTooLargeError, match="3"):
        buffer.add(header(1), b"CD")


def test_audio_before_complete_raises() -> None:
    buffer = AudioBuffer(TURN)
    buffer.add(header(1, final=True), b"B")

    with pytest.raises(ProtocolError, match="incomplete"):
        buffer.audio()
