"""Per-request files: how audio and text reach a model, whichever engine runs it.

Both engines hand the models files, never argv or the pipe: argv is readable
by any local user in `ps`, and a file keeps the pipe free of user content. A
request's files live in a temp directory under the service's work dir and are
removed when it ends.
"""

from __future__ import annotations

import contextlib
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Final

from onprem_jarvis.speech.exceptions import InvalidSpeechInputError

#: `tts_to_opus.py`'s default. The renderer's own default asks for a
#: documentary narration style, which is wrong for a conversational reply.
SPEAKING_INSTRUCTION: Final = "Speak clearly in a calm, friendly tone."

#: PyAV probes the content anyway; a matching suffix just helps it along.
_SUFFIX_BY_MIME: Final = {
    "audio/ogg": ".ogg",
    "audio/opus": ".ogg",
    "audio/webm": ".webm",
    "video/webm": ".webm",
    "audio/mp4": ".mp4",
    "audio/x-m4a": ".m4a",
    "audio/aac": ".aac",
    "audio/mpeg": ".mp3",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
}
_UNKNOWN_SUFFIX: Final = ".audio"


def suffix_for(mime: str) -> str:
    """Map `audio/webm;codecs=opus` and friends to a file suffix."""
    base_type = mime.split(";", 1)[0].strip().lower()
    return _SUFFIX_BY_MIME.get(base_type, _UNKNOWN_SUFFIX)


@contextlib.contextmanager
def staged_audio(work_dir: Path, audio: bytes, mime: str) -> Iterator[Path]:
    """A file holding `audio`, named for its type, removed afterwards.

    Raises:
        InvalidSpeechInputError: `audio` is empty.
    """
    if not audio:
        raise InvalidSpeechInputError("Audio upload is empty. Record something and resend.")
    with tempfile.TemporaryDirectory(prefix="jarvis-stt-", dir=work_dir) as temp:
        audio_path = Path(temp) / f"input{suffix_for(mime)}"
        audio_path.write_bytes(audio)
        yield audio_path


@contextlib.contextmanager
def staged_text(work_dir: Path, text: str) -> Iterator[tuple[Path, Path]]:
    """A file holding `text`, and where its audio is to be written; both removed afterwards.

    Raises:
        InvalidSpeechInputError: `text` is blank.
    """
    if not text.strip():
        raise InvalidSpeechInputError("Text is empty. Send at least one speakable word.")
    with tempfile.TemporaryDirectory(prefix="jarvis-tts-", dir=work_dir) as temp:
        text_path, audio_path = Path(temp) / "reply.txt", Path(temp) / "reply.ogg"
        text_path.write_text(text, encoding="utf-8")
        yield text_path, audio_path
