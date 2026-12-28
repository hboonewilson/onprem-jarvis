"""Delivery observation stays timing-only and measures complete sends."""

import struct

import pytest

from onprem_jarvis.bridge.startup_shadow import DeliveryShadow


def test_delivery_shadow_logs_real_opus_durations(logs: pytest.LogCaptureFixture) -> None:
    ticks = iter([0.0, 2.0, 5.0, 8.0])
    shadow = DeliveryShadow(lambda: next(ticks), "shadow-test")
    head = b"OpusHead" + bytes([1, 1]) + struct.pack("<H", 312)

    def page(payload: bytes, granule: int, flags: int) -> bytes:
        return (
            b"OggS"
            + bytes([0, flags])
            + struct.pack("<Q", granule)
            + bytes(12)
            + bytes([1, len(payload)])
            + payload
        )

    audio = page(head, 0, 2) + page(b"audio", 480312, 4)
    shadow.receive(audio)
    shadow.receive(audio)
    shadow.finish("shadow-test")
    observed = [r.__dict__ for r in logs.records if r.getMessage() == "bridge.tts.segment.observed"]
    assert [(r["arrival_ms"], r["duration_ms"]) for r in observed] == [(2000, 10000), (5000, 10000)]
    summaries = [r.__dict__ for r in logs.records if r.getMessage() == "bridge.tts.startup.shadow"]
    assert [r["saved_ms"] for r in summaries] == [6000, 6000, 6000, 0]
    assert all(r["gap_ms"] == 0 for r in summaries)
