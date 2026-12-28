"""Every turn logs one `bridge.turn.timeline`, however it ends."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator

import pytest

from onprem_jarvis.bridge.agent import ReplyDelta, ReplyFinal
from onprem_jarvis.bridge.turn_ports import SpeechSegment
from onprem_jarvis.core.correlation import correlation_fields

from .fake_turn_deps import FakeAgent
from .turn_rig import Rig, chunk, run, text_turn, voice_turn

TEXT_MARKS = [
    "agent_sent",
    "first_delta",
    "reply_final",
    "synthesized",
    "audio_sent",
    "audio_complete",
]


def timelines(logs: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in logs.records if r.getMessage() == "bridge.turn.timeline"]


def marks(record: logging.LogRecord) -> list[str]:
    names = [k.removesuffix("_ms") for k in vars(record) if k.endswith("_ms")]
    return [n for n in names if n != "total"]


def test_text_turn_marks_each_stage_in_order(logs: pytest.LogCaptureFixture) -> None:
    run(lambda r: r.turns.begin(text_turn()))

    [record] = timelines(logs)
    assert (record.turn, record.mode, record.outcome) == ("t-1", "text", "ok")
    assert marks(record) == TEXT_MARKS
    offsets = [getattr(record, f"{name}_ms") for name in TEXT_MARKS]
    assert offsets == sorted(offsets)


def test_voice_turn_also_marks_upload_and_transcription(logs: pytest.LogCaptureFixture) -> None:
    async def scenario(rig: Rig) -> None:
        await rig.turns.begin(voice_turn())
        await rig.turns.receive_audio(chunk(0, final=True), b"AA")

    run(scenario)

    [record] = timelines(logs)
    assert (record.mode, record.outcome) == ("voice", "ok")
    assert marks(record) == ["audio_received", "transcribed", *TEXT_MARKS]


def test_failed_turn_logs_its_error_code(logs: pytest.LogCaptureFixture) -> None:
    rig = Rig()
    rig.speech.fail_tts = True

    run(lambda r: r.turns.begin(text_turn()), rig)

    [record] = timelines(logs)
    assert record.outcome == "tts_failed"
    assert "synthesized" not in marks(record)


def test_silent_reply_is_its_own_outcome(logs: pytest.LogCaptureFixture) -> None:
    rig = Rig()
    rig.speech.nothing_to_say = True

    run(lambda r: r.turns.begin(text_turn()), rig)

    [record] = timelines(logs)
    assert record.outcome == "silent"


def test_superseded_turn_logs_cancelled(logs: pytest.LogCaptureFixture) -> None:
    rig = Rig(FakeAgent([ReplyDelta("It "), ReplyFinal("It is.")], block=True))

    async def scenario(r: Rig) -> None:
        await r.turns.begin(text_turn(turn="t-1"))
        await r.agent.started.wait()
        r.agent.release.set()
        await r.turns.begin(text_turn(turn="t-2"))

    run(scenario, rig)

    outcomes = {r.turn: r.outcome for r in timelines(logs)}
    assert outcomes == {"t-1": "cancelled", "t-2": "ok"}


def test_abort_while_recording_logs_cancelled(logs: pytest.LogCaptureFixture) -> None:
    async def scenario(r: Rig) -> None:
        await r.turns.begin(voice_turn())
        await r.turns.receive_audio(chunk(0), b"AA")
        await r.turns.abort("t-1")

    run(scenario)

    [record] = timelines(logs)
    assert record.outcome == "cancelled"
    assert marks(record) == []


def test_a_dropped_recording_logs_its_outcome(logs: pytest.LogCaptureFixture) -> None:
    async def scenario(r: Rig) -> None:
        await r.turns.begin(voice_turn())
        await r.turns.drop_recording("t-1")

    run(scenario)

    [record] = timelines(logs)
    assert record.outcome == "recording_dropped"


def test_each_turn_runs_with_its_own_timeline_correlation(logs: pytest.LogCaptureFixture) -> None:
    from .fake_turn_deps import FakeSpeech

    seen: list[str] = []

    class CorrelatedSpeech(FakeSpeech):
        async def synthesize_segments(self, text: str) -> AsyncIterator[SpeechSegment]:
            seen.append(correlation_fields()["correlation_id"])
            async for segment in super().synthesize_segments(text):
                yield segment

    async def scenario(rig: Rig) -> None:
        for turn in ("t-1", "t-2"):
            await rig.turns.begin(text_turn(turn=turn))
            await rig.turns.wait()
        assert correlation_fields() == {}

    run(scenario, Rig(speech=CorrelatedSpeech()))
    assert seen == [r.correlation_id for r in timelines(logs)]
    assert len(set(seen)) == 2
