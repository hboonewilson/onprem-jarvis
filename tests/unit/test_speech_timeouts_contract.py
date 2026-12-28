"""The bridge must give up on the speech service later than the service does.

Otherwise the service is still working on a request whose caller has gone,
and the caller sees a bare timeout instead of the service's own error (review
finding #6). Tests may import both sides; `src/` may not (`ARCHITECTURE.md`).
"""

from __future__ import annotations

from onprem_jarvis.bridge.speech_client import STT_TIMEOUT_S, TTS_TIMEOUT_S
from onprem_jarvis.speech.config import SpeechConfig


def test_bridge_waits_longer_than_speech_can_take_to_transcribe() -> None:
    config = SpeechConfig.from_env({})

    assert config.gpu_wait_s + config.transcribe_timeout_s < STT_TIMEOUT_S


def test_bridge_waits_longer_than_speech_can_take_to_synthesize() -> None:
    config = SpeechConfig.from_env({})

    assert config.gpu_wait_s + config.synthesize_timeout_s < TTS_TIMEOUT_S
