"""Agent streams cross the real speech API and return browser-ready audio."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest

from onprem_jarvis.bridge.channel import TTS_CHUNK_BYTES
from onprem_jarvis.speech.api import create_app
from onprem_jarvis.speech.config import SpeechConfig
from onprem_jarvis.speech.engine.base import Segment, SpeechEngine
from onprem_jarvis.speech.exceptions import EngineFailedError
from onprem_jarvis.speech.readiness import ReadinessProbe

from .tts_pipeline import FragmentedTransport, PipelineResult, run_pipeline

CORPUS = Path(__file__).parents[2] / "fixtures" / "tts_conversation.json"
CASES = json.loads(CORPUS.read_text()) + json.loads(
    (CORPUS.parent / "tts_continuity_timing.json").read_text()
)


@pytest.fixture
def engine(reply_ogg: bytes) -> Mock:
    """Replace GPU generation only; echo prepared speech as a caption."""
    engine = Mock(spec=SpeechEngine)

    def render(
        text: str, voice: str, on_segment: Callable[[Segment], None], cancel: object
    ) -> None:
        on_segment(Segment(reply_ogg, text))

    engine.synthesize_segments.side_effect = render
    return engine


def run_local(
    engine: Mock, tmp_path: Path, text: str, *, delta_chars: int = 7, fragment_bytes: int = 13
) -> PipelineResult:
    """Use the production speech API with fragmentable in-memory HTTP."""
    config = SpeechConfig.from_env({"SPEECH_WORK_DIR": str(tmp_path)})
    app = create_app(config, engine, ReadinessProbe({}))

    async def scenario() -> PipelineResult:
        transport = FragmentedTransport(httpx.ASGITransport(app), fragment_bytes)
        async with httpx.AsyncClient(transport=transport) as http:
            return await run_pipeline(http, text, delta_chars=delta_chars)

    return asyncio.run(scenario())


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_pipeline_prepares_agent_reply_before_rendering_and_preserves_written_answer(
    case: dict[str, str], engine: Mock, tmp_path: Path, reply_ogg: bytes
) -> None:
    result = run_local(engine, tmp_path, case["text"])

    assert result.final_text == case["text"]
    assert not result.errors
    if not case["spoken"]:
        engine.synthesize_segments.assert_not_called()
        assert result.segments == []
    else:
        assert engine.synthesize_segments.call_args.args[:2] == (case["spoken"], "Aiden")
        assert result.captions == [case["spoken"]]
        assert result.segments == [reply_ogg]
        result.assert_wire_contract()


@pytest.mark.parametrize("delta_chars", [1, 7, 10000])
@pytest.mark.parametrize("fragment_bytes", [1, 13, 100000])
def test_pipeline_agent_deltas_and_http_fragments_do_not_change_spoken_content(
    engine: Mock, tmp_path: Path, delta_chars: int, fragment_bytes: int
) -> None:
    text = "She said, “Wait for the full sentence.” Then continue at 3.5 times the pace."
    result = run_local(
        engine, tmp_path, text, delta_chars=delta_chars, fragment_bytes=fragment_bytes
    )

    assert result.captions == [text]
    result.assert_wire_contract()


def test_pipeline_multiple_segments_keep_captions_and_multiframe_audio_in_order(
    engine: Mock, tmp_path: Path, reply_ogg: bytes
) -> None:
    audio = [reply_ogg * (TTS_CHUNK_BYTES // len(reply_ogg) + 1), reply_ogg]

    def render(
        text: str, voice: str, on_segment: Callable[[Segment], None], cancel: object
    ) -> None:
        for caption, data in zip(["First sentence.", "Second sentence."], audio, strict=True):
            on_segment(Segment(data, caption))

    engine.synthesize_segments.side_effect = render
    result = run_local(engine, tmp_path, "First sentence. Second sentence.")

    assert result.captions == ["First sentence.", "Second sentence."]
    assert result.segments == audio
    assert len(result.audio_headers) > 3
    result.assert_wire_contract()


@pytest.mark.parametrize("after_first", [False, True])
def test_pipeline_synthesis_failure_keeps_text_and_terminates_partial_audio(
    engine: Mock, tmp_path: Path, reply_ogg: bytes, after_first: bool
) -> None:
    def render(
        text: str, voice: str, on_segment: Callable[[Segment], None], cancel: object
    ) -> None:
        if after_first:
            on_segment(Segment(reply_ogg, "First sentence."))
        raise EngineFailedError("Injected render failure")

    engine.synthesize_segments.side_effect = render
    result = run_local(engine, tmp_path, "First sentence. The remaining answer stays readable.")

    assert result.final_text.endswith("stays readable.")
    assert result.errors == ["tts_failed"]
    assert result.segments == ([reply_ogg] if after_first else [])
    assert bool(result.audio_headers) == after_first
    if after_first:
        result.assert_wire_contract()


def test_pipeline_long_reply_caps_audio_without_truncating_written_answer(
    engine: Mock, tmp_path: Path
) -> None:
    sentence = "This is a complete sentence that should be easy to say."
    text = " ".join([sentence] * 20)
    result = run_local(engine, tmp_path, text)

    assert result.final_text == text
    assert len(" ".join(result.captions)) <= 400
    assert result.captions[0].endswith(".")
    result.assert_wire_contract()
