"""The speech service: an OpenAI-shaped HTTP boundary over Whisper and Qwen.

Shells out to the proven scripts in the live voice-models install, so this
package needs no torch. The only Jarvis module allowed to touch the GPU.
Must not import `onprem_jarvis.protocol` or `onprem_jarvis.bridge` (see `ARCHITECTURE.md`).
"""

from onprem_jarvis.core.text_prep import prepare_for_speech
from onprem_jarvis.speech.api import create_app
from onprem_jarvis.speech.config import SpeechConfig
from onprem_jarvis.speech.engine import SpeechEngine
from onprem_jarvis.speech.exceptions import (
    EngineFailedError,
    EngineTimeoutError,
    GpuBusyError,
    InvalidSpeechInputError,
    SpeechError,
)

__all__ = [
    "EngineFailedError",
    "EngineTimeoutError",
    "GpuBusyError",
    "InvalidSpeechInputError",
    "SpeechConfig",
    "SpeechEngine",
    "SpeechError",
    "create_app",
    "prepare_for_speech",
]
