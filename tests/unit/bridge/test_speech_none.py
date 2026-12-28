"""`SPEECH_CLIENT=none`: the bridge answers in text and speaks nothing."""

from __future__ import annotations

import asyncio

import pytest

from onprem_jarvis.bridge.exceptions import TranscriptionError
from onprem_jarvis.bridge.speech import SpeechCapabilities
from onprem_jarvis.bridge.speech_none import NoSpeech
from onprem_jarvis.bridge.turn_ports import SpeechSegment
from onprem_jarvis.protocol import TurnPhase

from .turn_rig import Rig, chunk, run, text_turn, voice_turn


def segments(text: str = "It is noon.") -> list[SpeechSegment]:
    async def scenario() -> list[SpeechSegment]:
        return [segment async for segment in NoSpeech().synthesize_segments(text)]

    return asyncio.run(scenario())


def test_no_speech_declares_neither_transcription_nor_synthesis() -> None:
    assert NoSpeech().capabilities == SpeechCapabilities(transcription=False, synthesis=False)


def test_no_speech_synthesizes_no_segments() -> None:
    assert segments() == []


def test_no_speech_logs_the_reply_it_did_not_speak_without_its_words(
    logs: pytest.LogCaptureFixture,
) -> None:
    segments("the vault password is hunter2.")

    assert "bridge.speech.none.silent" in logs.messages
    assert "hunter2" not in logs.text


def test_no_speech_transcribe_fails_naming_the_setting_to_change() -> None:
    with pytest.raises(TranscriptionError, match="SPEECH_CLIENT"):
        asyncio.run(NoSpeech().transcribe(b"webm", "audio/webm"))


def test_a_text_turn_without_speech_replies_and_sends_no_audio() -> None:
    rig = run(lambda r: r.turns.begin(text_turn()), Rig(speech=NoSpeech()))

    assert rig.channel.types() == [
        "status:agent_running",
        "reply.delta",
        "reply.final",
        "status:synthesizing",
        "status:idle",
    ]
    assert rig.channel.audio == []
    assert rig.turns.phase is TurnPhase.IDLE


def test_a_voice_turn_without_speech_fails_on_the_recording_and_recovers() -> None:
    async def scenario(rig: Rig) -> None:
        await rig.turns.begin(voice_turn())
        await rig.turns.receive_audio(chunk(0, final=True), b"AA")

    rig = run(scenario, Rig(speech=NoSpeech()))

    assert [error.payload.code for error in rig.errors()] == ["stt_failed"]
    assert rig.turns.phase is TurnPhase.IDLE
