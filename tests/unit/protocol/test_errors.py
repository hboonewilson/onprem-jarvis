"""The error codes on the wire: renaming a member is free, changing a value is not."""

from __future__ import annotations

from onprem_jarvis.protocol import ErrorCode


def test_error_code_wire_values_are_the_protocol_contract() -> None:
    assert {code.value for code in ErrorCode} == {
        "protocol",
        "version",
        "audio_too_large",
        "internal",
        "gateway_unavailable",
        "agent_aborted",
        "agent_failed",
        "stt_failed",
        "stt_empty",
        "tts_failed",
        "skills_unavailable",
        "files_unavailable",
        "replay_unavailable",
        "attachment_refused",
    }


def test_the_agent_unavailable_code_keeps_its_pre_seam_value() -> None:
    assert ErrorCode.AGENT_UNAVAILABLE == "gateway_unavailable"
