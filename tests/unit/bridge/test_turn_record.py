"""Tests for the latest turn's record, kept from the frames sent for it."""

from __future__ import annotations

from onprem_jarvis.bridge.turn_record import TurnRecorder
from onprem_jarvis.protocol import (
    AttachmentInfo,
    Error,
    ErrorPayload,
    ReplyDelta,
    ReplyDeltaPayload,
    ReplyFinal,
    ReplyFinalPayload,
    ReplySegment,
    ReplySegmentPayload,
    Status,
    StatusPayload,
    Transcript,
    TranscriptPayload,
    TurnAbort,
    TurnContextPayload,
    TurnPhase,
)


def began(heard: str | None = None) -> TurnRecorder:
    recorder = TurnRecorder()
    recorder.begin(
        "t-1",
        session="s-1",
        phase=TurnPhase.RECEIVING_AUDIO,
        label="Listening…",
        context=TurnContextPayload(skills=["weather"]),
        heard=heard,
    )
    return recorder


def test_before_any_turn_there_is_no_record() -> None:
    assert TurnRecorder().record is None


def test_a_begun_turn_is_recorded_with_its_phase_and_context() -> None:
    record = began().record

    assert record is not None
    assert (record.turn, record.phase, record.label) == (
        "t-1",
        TurnPhase.RECEIVING_AUDIO,
        "Listening…",
    )
    assert record.context.skills == ["weather"]
    assert record.heard is None


def test_a_typed_turn_is_heard_from_the_start() -> None:
    assert began(heard="what time is it").record.heard == "what time is it"  # type: ignore[union-attr]


def test_status_moves_the_phase_and_label() -> None:
    recorder = began()

    recorder.apply(
        Status(turn="t-1", payload=StatusPayload(phase=TurnPhase.AGENT_RUNNING, label="Thinking…"))
    )

    assert recorder.record is not None
    assert (recorder.record.phase, recorder.record.label) == (TurnPhase.AGENT_RUNNING, "Thinking…")


def test_the_transcript_is_what_was_heard() -> None:
    recorder = began()

    recorder.apply(Transcript(turn="t-1", payload=TranscriptPayload(text="turn the lights on")))

    assert recorder.record is not None
    assert recorder.record.heard == "turn the lights on"


def test_deltas_build_the_reply_and_the_final_text_replaces_it() -> None:
    recorder = began()

    recorder.apply(ReplyDelta(turn="t-1", payload=ReplyDeltaPayload(text="It is ")))
    recorder.apply(ReplyDelta(turn="t-1", payload=ReplyDeltaPayload(text="noon")))
    so_far = recorder.record
    recorder.apply(ReplyFinal(turn="t-1", payload=ReplyFinalPayload(text="It is noon.")))

    assert so_far is not None
    assert recorder.record is not None
    assert (so_far.reply, so_far.answered) == ("It is noon", False)
    assert (recorder.record.reply, recorder.record.answered) == ("It is noon.", True)


def test_an_error_is_recorded() -> None:
    recorder = began()

    recorder.apply(Error(turn="t-1", payload=ErrorPayload(code="stt_failed", message="Try again.")))

    assert recorder.record is not None
    assert recorder.record.error == ErrorPayload(code="stt_failed", message="Try again.")


def test_frames_for_another_turn_or_no_turn_are_ignored() -> None:
    recorder = began()
    before = recorder.record

    recorder.apply(ReplyDelta(turn="t-0", payload=ReplyDeltaPayload(text="old")))
    recorder.apply(Error(payload=ErrorPayload(code="protocol", message="Bad frame.")))

    assert recorder.record == before


def test_frames_that_do_not_change_the_record_leave_it_alone() -> None:
    recorder = began()
    before = recorder.record

    recorder.apply(TurnAbort(turn="t-1"))

    assert recorder.record == before


def test_frames_before_any_turn_are_ignored() -> None:
    recorder = TurnRecorder()

    recorder.apply(ReplyDelta(turn="t-1", payload=ReplyDeltaPayload(text="x")))

    assert recorder.record is None


def test_a_new_turn_replaces_the_last_one() -> None:
    recorder = began()
    recorder.apply(ReplyFinal(turn="t-1", payload=ReplyFinalPayload(text="Done.")))

    recorder.begin(
        "t-2",
        session="s-1",
        phase=TurnPhase.AGENT_RUNNING,
        label="Thinking…",
        context=TurnContextPayload(),
        heard="again",
    )

    assert recorder.record is not None
    assert (recorder.record.turn, recorder.record.reply) == ("t-2", None)


def test_clear_forgets_the_turn() -> None:
    recorder = began()

    recorder.clear()

    assert recorder.record is None


def test_each_spoken_sentence_is_counted() -> None:
    recorder = began()

    for segment in range(3):
        caption = ReplySegmentPayload(segment=segment, text=f"Part {segment}.")
        recorder.apply(ReplySegment(turn="t-1", payload=caption))

    assert recorder.record is not None
    assert recorder.record.spoken == 3


def test_the_turns_agent_session_is_kept_until_cleared() -> None:
    recorder = began()

    kept = recorder.session
    recorder.clear()

    assert (kept, recorder.session) == ("s-1", None)


def test_the_record_names_the_turns_attachments() -> None:
    """`context.attachments` are ids. A page that connects mid-turn, or after
    a reload, never saw their `attachment.stored`, so it could otherwise only
    draw an opaque id on the chip."""
    recorder = TurnRecorder(names=lambda _, ids: tuple((one, "notes.md", 7) for one in ids))

    recorder.begin(
        "t-1",
        session="voice-1",
        phase=TurnPhase.AGENT_RUNNING,
        label="Working",
        context=TurnContextPayload(attachments=["abc123XYZ"]),
        heard="what is in this?",
    )

    record = recorder.record
    assert record is not None
    assert record.attachments == [AttachmentInfo(id="abc123XYZ", name="notes.md", bytes=7)]


def test_a_record_with_no_attachments_names_none() -> None:
    recorder = TurnRecorder(names=lambda _, ids: ())

    recorder.begin(
        "t-1",
        session="voice-1",
        phase=TurnPhase.AGENT_RUNNING,
        label="Working",
        context=TurnContextPayload(),
        heard="hello",
    )

    record = recorder.record
    assert record is not None
    assert record.attachments == []


def test_a_bridge_with_no_store_records_no_names() -> None:
    recorder = TurnRecorder()

    recorder.begin(
        "t-1",
        session="voice-1",
        phase=TurnPhase.AGENT_RUNNING,
        label="Working",
        context=TurnContextPayload(attachments=["abc123XYZ"]),
        heard="hello",
    )

    record = recorder.record
    assert record is not None
    assert record.attachments == []
