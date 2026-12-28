"""Per-request files: named for their type, refused when empty, removed afterwards."""

from __future__ import annotations

from pathlib import Path

import pytest

from onprem_jarvis.speech.engine.staging import staged_audio, staged_text, suffix_for
from onprem_jarvis.speech.exceptions import InvalidSpeechInputError


@pytest.mark.parametrize(
    ("mime", "suffix"),
    [("audio/webm;codecs=opus", ".webm"), ("AUDIO/MP4", ".mp4"), ("audio/x-mystery", ".audio")],
)
def test_suffix_for_maps_the_base_type_and_falls_back(mime: str, suffix: str) -> None:
    assert suffix_for(mime) == suffix


def test_staged_audio_is_a_typed_file_removed_afterwards(tmp_path: Path) -> None:
    with staged_audio(tmp_path, b"OggS", "audio/ogg") as path:
        assert path.read_bytes() == b"OggS"
        assert path.suffix == ".ogg"

    assert not path.exists()
    assert list(tmp_path.iterdir()) == []


def test_staged_text_writes_the_text_and_names_the_output(tmp_path: Path) -> None:
    with staged_text(tmp_path, "Hello.") as (text_path, audio_path):
        assert text_path.read_text(encoding="utf-8") == "Hello."
        assert audio_path.parent == text_path.parent
        assert not audio_path.exists()

    assert list(tmp_path.iterdir()) == []


def test_empty_audio_is_refused(tmp_path: Path) -> None:
    with pytest.raises(InvalidSpeechInputError, match="empty"), staged_audio(tmp_path, b"", "x"):
        pass


def test_blank_text_is_refused(tmp_path: Path) -> None:
    with pytest.raises(InvalidSpeechInputError, match="empty"), staged_text(tmp_path, "  "):
        pass
