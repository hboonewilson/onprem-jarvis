"""One turn, from `turn.begin` back to idle -- including when a step fails."""

from __future__ import annotations

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from onprem_jarvis.bridge.agent import (
    AgentEvent,
    ReplyDelta,
    ReplyFinal,
    RunAborted,
    RunFailed,
    ToolActivity,
)
from onprem_jarvis.bridge.exceptions import GatewayConnectionError
from onprem_jarvis.bridge.skills import SkillCatalog
from onprem_jarvis.protocol import (
    Transcript,
    TurnBegin,
    TurnBeginPayload,
    TurnContextPayload,
    TurnMode,
    TurnPhase,
)

from .fake_turn_deps import FakeAgent, FakeSkillSource, FakeSpeech
from .turn_rig import SESSION, Rig, chunk, run, text_turn, voice_turn


def test_text_turn_streams_reply_then_speaks_then_idles() -> None:
    rig = run(lambda r: r.turns.begin(text_turn()))

    # "noon." has no whitespace after it, so it is held for reply.final.
    assert rig.channel.types() == [
        "status:agent_running",
        "reply.delta",
        "reply.final",
        "status:synthesizing",
        "reply.segment",
        "status:idle",
    ]
    assert rig.agent.sent == [(SESSION, "what time is it")]
    assert rig.speech.synthesized == ["It is noon."]
    assert rig.channel.audio == [("t-1", b"OggS")]
    assert {m.turn for m in rig.channel.messages} == {"t-1"}
    assert rig.turns.phase is TurnPhase.IDLE


def test_voice_turn_reassembles_audio_transcribes_and_answers() -> None:
    async def scenario(rig: Rig) -> None:
        await rig.turns.begin(voice_turn())
        await rig.turns.receive_audio(chunk(1, final=True), b"BB")
        await rig.turns.receive_audio(chunk(0), b"AA")

    rig = run(scenario)

    assert rig.speech.transcribed == [(b"AABB", "audio/mp4")]
    assert rig.channel.types()[:4] == [
        "status:receiving_audio",
        "status:transcribing",
        "transcript",
        "status:agent_running",
    ]
    assert rig.agent.sent == [(SESSION, "what time is it")]
    assert rig.channel.types()[-1] == "status:idle"


def test_text_turn_with_brief_prompt_prefixes_only_the_agent_bound_text() -> None:
    rig = Rig(brief_prompt="Be brief.")
    run(lambda r: r.turns.begin(text_turn(text="what time is it")), rig)
    assert rig.agent.sent == [(SESSION, "Be brief.\n\nwhat time is it")]


def test_voice_turn_with_brief_prompt_transcript_keeps_the_user_words_only() -> None:
    rig = Rig(brief_prompt="Be brief.")

    async def scenario(r: Rig) -> None:
        await r.turns.begin(voice_turn())
        await r.turns.receive_audio(chunk(0), b"a")
        await r.turns.receive_audio(chunk(1, final=True), b"")

    run(scenario, rig)
    transcripts = [m for m in rig.channel.messages if isinstance(m, Transcript)]
    assert [t.payload.text for t in transcripts] == [rig.speech.transcript]
    assert rig.agent.sent == [(SESSION, f"Be brief.\n\n{rig.speech.transcript}")]


def test_text_turn_without_brief_prompt_sends_the_user_text_unchanged() -> None:
    rig = Rig()
    run(lambda r: r.turns.begin(text_turn(text="what time is it")), rig)
    assert rig.agent.sent == [(SESSION, "what time is it")]


def test_tool_activity_sets_coarse_status_once() -> None:
    events: list[AgentEvent] = [
        ToolActivity("exec", "start"),
        ToolActivity("exec", "result"),
        ReplyFinal("ok"),
    ]
    rig = Rig(agent=FakeAgent(events))

    run(lambda r: r.turns.begin(text_turn()), rig)

    labels = [m.payload.label for m in rig.channel.messages if m.type == "status"]  # type: ignore[union-attr]
    assert labels.count("Using tools…") == 1
    assert not any("exec" in label for label in labels)


def test_empty_final_reply_is_not_spoken() -> None:
    rig = Rig(agent=FakeAgent([ReplyFinal("  ")]))

    run(lambda r: r.turns.begin(text_turn()), rig)

    assert rig.speech.synthesized == []
    assert rig.channel.types()[-1] == "status:idle"


def test_tts_failure_still_delivers_final_text() -> None:
    rig = Rig()
    rig.speech.fail_tts = True

    run(lambda r: r.turns.begin(text_turn()), rig)

    types = rig.channel.types()
    assert "reply.final" in types
    assert types.index("reply.final") < types.index("error")
    assert rig.errors()[0].payload.code == "tts_failed"
    assert rig.errors()[0].payload.retryable is False
    assert types[-1] == "status:idle"
    assert rig.channel.audio == []


def test_reply_with_nothing_speakable_ends_quietly_with_its_text(
    logs: pytest.LogCaptureFixture,
) -> None:
    rig = Rig()
    rig.speech.nothing_to_say = True

    run(lambda r: r.turns.begin(text_turn()), rig)

    types = rig.channel.types()
    assert "reply.final" in types
    assert "error" not in types
    assert types[-1] == "status:idle"
    assert "bridge.turn.silent" in logs.messages


def test_stt_failure_returns_to_idle_with_retryable_error() -> None:
    rig = Rig()
    rig.speech.fail_stt = True

    async def scenario(r: Rig) -> None:
        await r.turns.begin(voice_turn())
        await r.turns.receive_audio(chunk(0, final=True), b"A")

    run(scenario, rig)

    assert rig.errors()[0].payload.code == "stt_failed"
    assert rig.errors()[0].payload.retryable is True
    assert rig.agent.sent == []
    assert rig.channel.types()[-1] == "status:idle"


def test_empty_transcript_is_a_retryable_error() -> None:
    rig = Rig(speech=FakeSpeech(transcript="   "))

    async def scenario(r: Rig) -> None:
        await r.turns.begin(voice_turn())
        await r.turns.receive_audio(chunk(0, final=True), b"A")

    run(scenario, rig)

    assert rig.errors()[0].payload.code == "stt_empty"
    assert rig.agent.sent == []


def test_agent_failure_reports_error_and_skips_tts() -> None:
    rig = Rig(agent=FakeAgent([RunFailed("timeout", "model timed out")]))

    run(lambda r: r.turns.begin(text_turn()), rig)

    assert rig.errors()[0].payload.code == "agent_failed"
    assert rig.errors()[0].payload.retryable is True
    assert rig.speech.synthesized == []


def test_agent_aborted_elsewhere_reports_error() -> None:
    rig = Rig(agent=FakeAgent([RunAborted()]))

    run(lambda r: r.turns.begin(text_turn()), rig)

    assert rig.errors()[0].payload.code == "agent_aborted"


def test_gateway_unavailable_reports_retryable_error() -> None:
    rig = Rig()
    rig.agent.error = GatewayConnectionError("gateway down")

    run(lambda r: r.turns.begin(text_turn()), rig)

    assert rig.errors()[0].payload.code == "gateway_unavailable"
    assert rig.errors()[0].payload.retryable is True
    assert rig.channel.types()[-1] == "status:idle"


def test_run_ending_without_terminal_event_is_an_agent_failure() -> None:
    rig = Rig(agent=FakeAgent([ReplyDelta("half")]))

    run(lambda r: r.turns.begin(text_turn()), rig)

    assert rig.errors()[0].payload.code == "agent_failed"


def test_unexpected_failure_is_logged_and_reported(logs: pytest.LogCaptureFixture) -> None:
    rig = Rig()
    rig.agent.error = RuntimeError("boom")

    run(lambda r: r.turns.begin(text_turn()), rig)

    assert rig.errors()[0].payload.code == "internal"
    assert "bridge.turn.failed" in logs.messages
    assert rig.turns.phase is TurnPhase.IDLE


def test_turn_steps_are_traced(spans: InMemorySpanExporter) -> None:
    run(lambda r: r.turns.begin(text_turn()))

    names = {s.name for s in spans.get_finished_spans()}
    assert {"bridge.turn.TurnController.begin", "bridge.turn_steps.TurnSteps._run_agent"} <= names


def _delta_text(rig: Rig) -> str:
    return "".join(m.payload.text for m in rig.channel.messages if m.type == "reply.delta")


def test_secret_split_across_deltas_never_reaches_the_browser_mid_stream() -> None:
    events: list[AgentEvent] = [
        ReplyDelta("the key is sk-abcdefgh"),
        ReplyDelta("ijklmnopqrstu ok"),
        ReplyFinal("the key is sk-abcdefghijklmnopqrstu ok"),
    ]

    rig = run(lambda r: r.turns.begin(text_turn()), Rig(FakeAgent(events)))

    assert "abcdefgh" not in _delta_text(rig)


def test_spoken_reply_is_redacted_before_synthesis() -> None:
    events: list[AgentEvent] = [ReplyFinal("The password: hunter2 is set.")]

    rig = run(lambda r: r.turns.begin(text_turn()), Rig(FakeAgent(events)))

    assert rig.speech.synthesized == ["The password: [redacted] is set."]


def test_text_turn_with_attached_skills_sends_them_as_references() -> None:
    """The tray's skills reach the agent as `$name`, as Telegram's `/skill` does."""
    skills = SkillCatalog(FakeSkillSource("weather"))
    rig = Rig(brief_prompt="Be brief.", skills=skills)
    begin = TurnBegin(
        turn="t-1",
        payload=TurnBeginPayload(
            mode=TurnMode.TEXT, text="rain?", context=TurnContextPayload(skills=["weather"])
        ),
    )

    run(lambda r: r.turns.begin(begin), rig)

    assert rig.agent.sent == [(SESSION, "Be brief.\n\n$weather\n\nrain?")]
