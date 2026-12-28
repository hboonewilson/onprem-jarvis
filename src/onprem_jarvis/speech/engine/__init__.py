"""Speech engines: the interfaces, the reference-script wrappers, and the GPU guard."""

from onprem_jarvis.speech.engine.base import SpeechEngine, Synthesizer, Transcriber
from onprem_jarvis.speech.engine.qwen import QwenEngine
from onprem_jarvis.speech.engine.resident import ResidentEngine
from onprem_jarvis.speech.engine.serialized import SerializedSpeechEngine
from onprem_jarvis.speech.engine.supervisor import WorkerSupervisor
from onprem_jarvis.speech.engine.whisper import WhisperEngine

__all__ = [
    "QwenEngine",
    "ResidentEngine",
    "SerializedSpeechEngine",
    "SpeechEngine",
    "Synthesizer",
    "Transcriber",
    "WhisperEngine",
    "WorkerSupervisor",
]
