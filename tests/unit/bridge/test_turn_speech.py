"""A turn speaks its reply segment by segment, as the speech service renders it."""

from __future__ import annotations

import asyncio

import pytest

from onprem_jarvis.bridge.turn_speech import speak_reply

from .fake_turn_deps import FakeSpeech, RecordingChannel
from .turn_rig import Rig, run, text_turn


def test_each_segment_is_sent_in_order_then_the_audio_ends() -> None:
    rig = Rig(speech=FakeSpeech(segments=[b"OggS-one", b"OggS-two"]))

    run(lambda r: r.turns.begin(text_turn()), rig)

    assert rig.channel.audio == [("t-1", b"OggS-one"), ("t-1", b"OggS-two")]
    assert rig.channel.ended == ["t-1"]
    assert rig.errors() == []


def test_each_segment_is_captioned_just_before_its_audio() -> None:
    rig = Rig(speech=FakeSpeech(segments=[b"OggS-one", b"OggS-two"]))

    run(lambda r: r.turns.begin(text_turn()), rig)

    captions = [m for m in rig.channel.messages if m.type == "reply.segment"]
    assert [(m.turn, m.payload.segment, m.payload.text) for m in captions] == [
        ("t-1", 0, "Part 0."),
        ("t-1", 1, "Part 1."),
    ]
    spoken = [k for k in rig.channel.sent if k in ("reply.segment", "audio")]
    assert spoken == ["reply.segment", "audio", "reply.segment", "audio"]


def test_a_failure_after_a_segment_ends_the_audio_and_reports_it() -> None:
    rig = Rig(speech=FakeSpeech(segments=[b"OggS-one", b"OggS-two"]))
    rig.speech.fail_tts_after = 1

    run(lambda r: r.turns.begin(text_turn()), rig)

    assert rig.channel.audio == [("t-1", b"OggS-one")]
    assert rig.channel.ended == ["t-1"]
    [error] = rig.errors()
    assert error.payload.code == "tts_failed"
    assert "part-way" in error.payload.message
    assert error.payload.retryable is False
    types = rig.channel.types()
    assert types.index("reply.final") < types.index("error")


def test_a_failure_before_any_segment_sends_no_audio() -> None:
    rig = Rig()
    rig.speech.fail_tts = True

    run(lambda r: r.turns.begin(text_turn()), rig)

    assert (rig.channel.audio, rig.channel.ended) == ([], [])
    assert rig.errors()[0].payload.code == "tts_failed"


def test_nothing_speakable_sends_no_audio_and_no_end() -> None:
    rig = Rig()
    rig.speech.nothing_to_say = True

    run(lambda r: r.turns.begin(text_turn()), rig)

    assert (rig.channel.audio, rig.channel.ended) == ([], [])


def test_each_segment_and_the_whole_reply_are_logged_by_size(
    logs: pytest.LogCaptureFixture,
) -> None:
    rig = Rig(speech=FakeSpeech(segments=[b"OggS-one", b"OggS-2"]))

    run(lambda r: r.turns.begin(text_turn()), rig)

    sent = [r.__dict__ for r in logs.records if r.getMessage() == "bridge.turn.segment.sent"]
    assert [(s["segment"], s["audio_bytes"]) for s in sent] == [(0, 8), (1, 6)]
    [spoken] = [r.__dict__ for r in logs.records if r.getMessage() == "bridge.turn.spoken"]
    assert (spoken["segments"], spoken["audio_bytes"]) == (2, 14)


def test_marks_follow_the_first_segment_and_the_end() -> None:
    marked: list[tuple[str, int]] = []
    channel = RecordingChannel()
    speech = FakeSpeech(segments=[b"A", b"B"])

    def mark(name: str) -> None:
        marked.append((name, len(channel.audio)))

    asyncio.run(speak_reply(speech, channel, "t-1", "Hi. There.", mark=mark))

    assert marked == [("synthesized", 0), ("audio_sent", 1), ("audio_complete", 2)]


def test_shadow_logs_unknown_duration_without_changing_delivery(
    logs: pytest.LogCaptureFixture,
) -> None:
    rig = Rig(speech=FakeSpeech(segments=[b"OggS-one", b"OggS-two"]))
    run(lambda r: r.turns.begin(text_turn()), rig)
    rows = [r.__dict__ for r in logs.records if r.getMessage() == "bridge.tts.startup.shadow"]
    assert len(rows) == 4
    assert all(row["saved_ms"] == 0 and row["unknown_duration"] == 1 for row in rows)
    assert rig.channel.ended == ["t-1"]
