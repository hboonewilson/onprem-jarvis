"""Causal startup decisions and duration parsing."""

import struct

import pytest

from onprem_jarvis.core.startup import StartupShadow, opus_duration


def page(payload: bytes, granule: int = 0, flags: int = 0) -> bytes:
    """Build a minimal Ogg page for parsing tests."""
    return (
        b"OggS"
        + bytes([0, flags])
        + struct.pack("<Q", granule)
        + bytes(12)
        + bytes([1, len(payload)])
        + payload
    )


def test_opus_duration_subtracts_preskip() -> None:
    audio = page(b"OpusHead" + bytes([1, 1]) + struct.pack("<H", 312))
    audio += page(b"data", 48312, 4)
    assert opus_duration(audio) == 1.0


@pytest.mark.parametrize(
    "audio", [b"", b"bad", page(b"vorbis"), page(b"OpusHead"), page(b"x", 48000, 4)]
)
def test_opus_duration_unknown_returns_none(audio: bytes) -> None:
    assert opus_duration(audio) is None


def test_shadow_uses_only_received_audio() -> None:
    shadow = StartupShadow(reserve_s=4)
    shadow.receive(2, 2.5)
    assert shadow.started_s is None
    shadow.receive(5, 3.75)
    assert shadow.started_s == 5
    shadow.receive(12, 2.5)
    assert shadow.gap_s == 2
    assert shadow.finish(12)["saved_ms"] == 7000


def test_shadow_unknown_duration_disables_early_start() -> None:
    shadow = StartupShadow(reserve_s=4)
    shadow.receive(2, None)
    shadow.receive(3, 20)
    assert shadow.finish(4)["saved_ms"] == 0


def test_shadow_prediction_requires_two_intervals_and_margin() -> None:
    shadow = StartupShadow(reserve_s=1, predict=True)
    shadow.receive(2, 10)
    assert shadow.started_s is None
    shadow.receive(6, 1)
    assert shadow.started_s is None
    shadow.receive(10, 1)
    assert shadow.started_s == 10


def test_shadow_empty_reply_has_no_savings() -> None:
    assert StartupShadow().finish(1)["saved_ms"] == 0


@pytest.mark.parametrize(
    "mutation", ["version", "truncated", "serial", "after_end", "granule", "table"]
)
def test_opus_duration_rejects_unsupported_pages(mutation: str) -> None:
    head = page(b"OpusHead" + bytes([1, 1]) + struct.pack("<H", 312))
    tail = page(b"data", 48312, 4)
    if mutation == "version":
        head = head[:4] + b"\x01" + head[5:]
    elif mutation == "truncated":
        tail = tail[:-1]
    elif mutation == "serial":
        tail = tail[:14] + b"xxxx" + tail[18:]
    elif mutation == "after_end":
        tail += page(b"x")
    elif mutation == "granule":
        tail = page(b"x", 2**64 - 1, 4)
    else:
        tail = tail[:26] + bytes([255])
    assert opus_duration(head + tail) is None


def test_shadow_late_unknown_duration_is_visible() -> None:
    shadow = StartupShadow(reserve_s=1)
    shadow.receive(1, 10)
    shadow.receive(2, float("nan"))
    assert shadow.finish(3)["unknown_duration"] == 1


def test_six_second_reserve_cannot_guarantee_future_supply() -> None:
    shadow = StartupShadow(reserve_s=6)
    shadow.receive(2, 7.5)
    shadow.receive(20, 2.5)
    assert shadow.finish(20)["gap_ms"] == 12000


def test_identical_prefixes_make_identical_decisions() -> None:
    first = StartupShadow(reserve_s=6)
    second = StartupShadow(reserve_s=6)
    for shadow in (first, second):
        shadow.receive(2, 2.5)
        shadow.receive(4, 7.5)
    assert first.started_s == second.started_s == 4
    first.receive(6, 1)
    second.receive(30, 1)
    assert first.started_s == second.started_s
    assert first.gap_s == 0 < second.gap_s
