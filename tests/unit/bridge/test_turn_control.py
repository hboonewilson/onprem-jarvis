"""Turn control: abort, supersede, shutdown, dropping a cut-off recording, the record."""

from __future__ import annotations

import pytest

from onprem_jarvis.bridge.exceptions import GatewayConnectionError
from onprem_jarvis.protocol import (
    TurnBegin,
    TurnBeginPayload,
    TurnContextPayload,
    TurnMode,
    TurnPhase,
)

from .fake_turn_deps import FakeAgent
from .turn_rig import REPLY, SESSION, Rig, chunk, run, text_turn, voice_turn


def test_abort_mid_turn_aborts_gateway_and_idles() -> None:
    rig = Rig(agent=FakeAgent(REPLY, block=True))

    async def scenario(r: Rig) -> None:
        await r.turns.begin(text_turn())
        await r.agent.started.wait()
        await r.turns.abort("t-1")

    run(scenario, rig)

    assert rig.agent.aborted == [SESSION]
    assert "reply.final" not in rig.channel.types()
    assert rig.channel.types()[-1] == "status:idle"
    assert rig.turns.phase is TurnPhase.IDLE


def test_new_turn_supersedes_in_flight_turn() -> None:
    rig = Rig(agent=FakeAgent(REPLY, block=True))

    async def scenario(r: Rig) -> None:
        await r.turns.begin(text_turn("t-1", "first"))
        await r.agent.started.wait()
        r.agent.block = False
        await r.turns.begin(text_turn("t-2", "second"))

    run(scenario, rig)

    assert rig.agent.aborted == [SESSION]
    assert [text for _, text in rig.agent.sent] == ["first", "second"]
    finals = [m.turn for m in rig.channel.messages if m.type == "reply.final"]
    assert finals == ["t-2"]


def test_abort_while_receiving_audio_discards_recording() -> None:
    async def scenario(r: Rig) -> None:
        await r.turns.begin(voice_turn())
        await r.turns.receive_audio(chunk(0), b"A")
        await r.turns.abort("t-1")
        await r.turns.receive_audio(chunk(1, final=True), b"B")

    rig = run(scenario)

    assert rig.speech.transcribed == []
    assert rig.agent.aborted == []
    assert rig.channel.types()[-1] == "status:idle"


def test_abort_when_idle_does_nothing() -> None:
    rig = run(lambda r: r.turns.abort("t-9"))

    assert rig.agent.aborted == []
    assert rig.channel.messages == []


def test_abort_for_other_turn_is_ignored() -> None:
    rig = Rig(agent=FakeAgent(REPLY, block=True))

    async def scenario(r: Rig) -> None:
        await r.turns.begin(text_turn())
        await r.agent.started.wait()
        await r.turns.abort("t-old")
        r.agent.release.set()

    run(scenario, rig)

    assert rig.agent.aborted == []
    assert "reply.final" in rig.channel.types()


def test_abort_failure_is_logged_and_turn_still_cancelled(logs: pytest.LogCaptureFixture) -> None:
    class FailingAbortAgent(FakeAgent):
        async def abort(self, session_key: str) -> None:
            raise GatewayConnectionError("gateway gone")

    rig = Rig(agent=FailingAbortAgent(REPLY, block=True))

    async def scenario(r: Rig) -> None:
        await r.turns.begin(text_turn())
        await r.agent.started.wait()
        await r.turns.abort(None)

    run(scenario, rig)

    assert "bridge.turn.abort.failed" in logs.messages
    assert rig.turns.phase is TurnPhase.IDLE


def test_shutdown_aborts_in_flight_turn() -> None:
    rig = Rig(agent=FakeAgent(REPLY, block=True))

    async def scenario(r: Rig) -> None:
        await r.turns.begin(text_turn())
        await r.agent.started.wait()
        await r.turns.shutdown()

    run(scenario, rig)

    assert rig.agent.aborted == [SESSION]


def test_begin_without_turn_id_is_a_protocol_error() -> None:
    rig = run(lambda r: r.turns.begin(text_turn(turn=None)))

    assert rig.errors()[0].payload.code == "protocol"
    assert rig.agent.sent == []


@pytest.mark.parametrize("text", [None, "", "   "])
def test_text_turn_without_text_is_a_protocol_error(text: str | None) -> None:
    rig = run(lambda r: r.turns.begin(text_turn(text=text)))

    assert rig.errors()[0].payload.code == "protocol"
    assert rig.agent.sent == []


def test_audio_while_idle_is_ignored(logs: pytest.LogCaptureFixture) -> None:
    rig = run(lambda r: r.turns.receive_audio(chunk(0, final=True), b"A"))

    assert rig.speech.transcribed == []
    assert "bridge.turn.audio.ignored" in logs.messages


def test_audio_for_other_turn_is_ignored() -> None:
    async def scenario(r: Rig) -> None:
        await r.turns.begin(voice_turn("t-1"))
        await r.turns.receive_audio(chunk(0, final=True, turn="t-0"), b"A")

    rig = run(scenario)

    assert rig.speech.transcribed == []
    assert rig.turns.phase is TurnPhase.RECEIVING_AUDIO


def test_recording_over_cap_is_rejected() -> None:
    async def scenario(r: Rig) -> None:
        await r.turns.begin(voice_turn())
        await r.turns.receive_audio(chunk(0), b"x" * 65)

    rig = run(scenario)

    assert rig.errors()[0].payload.code == "audio_too_large"
    assert rig.turns.phase is TurnPhase.IDLE


def test_bad_chunk_sequence_is_a_protocol_error() -> None:
    async def scenario(r: Rig) -> None:
        await r.turns.begin(voice_turn())
        await r.turns.receive_audio(chunk(0, final=True), b"A")
        await r.turns.wait()
        await r.turns.begin(voice_turn("t-2"))
        await r.turns.receive_audio(chunk(1, final=True, turn="t-2"), b"A")
        await r.turns.receive_audio(chunk(2, turn="t-2"), b"B")

    rig = run(scenario)

    assert rig.errors()[-1].payload.code == "protocol"


def test_new_session_stops_the_turn_and_sends_the_next_one_to_a_fresh_key() -> None:
    """End session: the old conversation is aborted on its own key, then left alone."""
    rig = Rig(agent=FakeAgent(REPLY, block=True))

    async def scenario(r: Rig) -> None:
        await r.turns.begin(text_turn("t-1", "first"))
        await r.agent.started.wait()
        r.agent.block = False
        await r.turns.new_session()
        await r.turns.begin(text_turn("t-2", "second"))

    run(scenario, rig)

    assert rig.agent.aborted == [SESSION]
    keys = [key for key, _ in rig.agent.sent]
    assert keys[0] == SESSION
    assert keys[1] == rig.sessions.current != SESSION
    assert rig.turns.phase is TurnPhase.IDLE


def test_new_session_when_idle_just_rotates() -> None:
    rig = Rig()

    run(lambda r: r.turns.new_session(), rig)

    assert rig.agent.aborted == []
    assert rig.sessions.current != SESSION


def test_a_voice_turn_begins_its_record_receiving_audio() -> None:
    rig = run(lambda r: r.turns.begin(voice_turn()))

    assert rig.channel.began == [("t-1", TurnPhase.RECEIVING_AUDIO, None, [])]
    assert rig.channel.sent[:2] == ["began", "status"]


def test_a_typed_turn_begins_its_record_with_its_text_and_context() -> None:
    begin = TurnBegin(
        turn="t-1",
        payload=TurnBeginPayload(
            mode=TurnMode.TEXT, text=" hi ", context=TurnContextPayload(skills=["weather"])
        ),
    )

    rig = run(lambda r: r.turns.begin(begin))

    assert rig.channel.began == [("t-1", TurnPhase.AGENT_RUNNING, "hi", ["weather"])]


def test_a_refused_turn_begins_no_record() -> None:
    rig = run(lambda r: r.turns.begin(text_turn(text="  ")))

    assert rig.channel.began == []


def test_dropping_a_recording_still_coming_in_returns_to_idle(
    logs: pytest.LogCaptureFixture,
) -> None:
    """Its page left mid-recording, so the rest of it can never arrive."""

    async def scenario(r: Rig) -> None:
        await r.turns.begin(voice_turn())
        await r.turns.receive_audio(chunk(0), b"A")
        await r.turns.drop_recording("t-1")
        await r.turns.receive_audio(chunk(1, final=True), b"B")

    rig = run(scenario)

    assert rig.speech.transcribed == []
    assert rig.channel.types()[-1] == "status:idle"
    assert "bridge.turn.recording.dropped" in logs.messages


def test_dropping_a_finished_recording_leaves_the_turn_running() -> None:
    async def scenario(r: Rig) -> None:
        await r.turns.begin(voice_turn())
        await r.turns.receive_audio(chunk(0, final=True), b"A")
        await r.turns.drop_recording("t-1")

    rig = run(scenario)

    assert rig.agent.aborted == []
    assert "reply.final" in rig.channel.types()


def test_dropping_another_turns_recording_is_ignored() -> None:
    async def scenario(r: Rig) -> None:
        await r.turns.begin(voice_turn("t-2"))
        await r.turns.drop_recording("t-1")
        await r.turns.receive_audio(chunk(0, final=True, turn="t-2"), b"A")

    rig = run(scenario)

    assert len(rig.speech.transcribed) == 1


def test_new_session_forgets_the_latest_turn() -> None:
    rig = run(lambda r: r.turns.new_session())

    assert rig.channel.sessions_ended == 1


def test_each_turn_is_recorded_in_the_current_agent_session() -> None:
    async def scenario(r: Rig) -> None:
        await r.turns.begin(text_turn("t-1"))
        await r.turns.wait()
        await r.turns.new_session()
        await r.turns.begin(text_turn("t-2"))

    rig = run(scenario)

    assert rig.channel.began_in[0] == SESSION
    assert rig.channel.began_in[1].startswith(f"{SESSION}-")
