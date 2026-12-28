"""Quality gates must catch smoothness regressions even when delivery is timely."""

from typing import Any

import pytest

from .tts_audio import assert_audio_quality


@pytest.fixture
def report() -> dict[str, Any]:
    """A gap-free delivery with fragmented phrasing and excessive encoded silence."""
    return {"max_supply_gap_s": 0.0, "mid_phrase_boundaries": [0, 2], "silences": [0.8, 10.2]}


def test_audio_quality_supply_gate_does_not_claim_natural_phrasing(report: dict[str, Any]) -> None:
    assert_audio_quality(report, {"JARVIS_TTS_MAX_GAP_S": "0"})


@pytest.mark.parametrize(
    ("setting", "limit"),
    [("JARVIS_TTS_MAX_MID_PHRASE", "0"), ("JARVIS_TTS_MAX_SILENCE_S", "1")],
)
def test_audio_quality_encoded_pauses_fail_despite_zero_supply_gaps(
    report: dict[str, Any], setting: str, limit: str
) -> None:
    with pytest.raises(AssertionError, match=setting):
        assert_audio_quality(report, {setting: limit})


def test_audio_quality_late_supply_fails_its_own_gate(report: dict[str, Any]) -> None:
    report["max_supply_gap_s"] = 0.6
    with pytest.raises(AssertionError, match="MAX_GAP"):
        assert_audio_quality(report, {"JARVIS_TTS_MAX_GAP_S": "0.5"})


def test_audio_quality_buffering_gate_checks_the_selected_playback_timing(
    report: dict[str, Any],
) -> None:
    report["max_supply_gap_s"] = 3
    report["buffering"] = {"whole_reply": {"max_supply_gap_s": 0, "silences": [0.4]}}
    assert_audio_quality(
        report,
        {
            "JARVIS_TTS_PLAYBACK": "whole_reply",
            "JARVIS_TTS_MAX_GAP_S": "0",
            "JARVIS_TTS_MAX_SILENCE_S": "1",
        },
    )


def test_audio_quality_buffering_cannot_hide_unnatural_generation_boundaries(
    report: dict[str, Any],
) -> None:
    report["buffering"] = {"whole_reply": {"max_supply_gap_s": 0, "silences": [0.4]}}
    with pytest.raises(AssertionError, match="MAX_MID_PHRASE"):
        assert_audio_quality(
            report, {"JARVIS_TTS_PLAYBACK": "whole_reply", "JARVIS_TTS_MAX_MID_PHRASE": "0"}
        )


def test_audio_quality_unknown_playback_scenario_is_rejected(report: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="Unknown playback"):
        assert_audio_quality(report, {"JARVIS_TTS_PLAYBACK": "typo"})
