"""The `.env` reading and checks the bridge and the speech service share."""

from __future__ import annotations

from pathlib import Path

import pytest

from onprem_jarvis.core.env import is_client_name, is_placeholder, parse_env_file
from onprem_jarvis.core.exceptions import ConfigError


@pytest.mark.parametrize("value", ["changeme", " CHANGE_ME ", "<token>", "<gateway token>", "TODO"])
def test_every_services_template_placeholder_is_one(value: str) -> None:
    assert is_placeholder(value)


def test_a_real_looking_token_is_not_a_placeholder() -> None:
    assert not is_placeholder("speech-tok-abcdef123456")


@pytest.mark.parametrize("name", ["pi", "relay", "gpu-host", "host.lan_2", "x" * 32])
def test_short_machine_names_are_client_names(name: str) -> None:
    assert is_client_name(name)


@pytest.mark.parametrize("name", ["", "two words", "line\nbreak", "x" * 33, "a/b"])
def test_anything_that_could_break_a_log_line_is_not(name: str) -> None:
    assert not is_client_name(name)


def test_parse_env_file_reads_pairs_comments_and_quotes(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\n\nBRIDGE_PORT=8080\nexport TTS_VOICE='Ryan'\nX=\"a=b\"\nY = spaced \n"
    )

    assert parse_env_file(env_file) == {
        "BRIDGE_PORT": "8080",
        "TTS_VOICE": "Ryan",
        "X": "a=b",
        "Y": "spaced",
    }


def test_parse_env_file_missing_file_returns_empty(tmp_path: Path) -> None:
    assert parse_env_file(tmp_path / ".env") == {}


def test_parse_env_file_line_without_equals_raises_with_line_number(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("A=1\nnot a pair\n")

    with pytest.raises(ConfigError, match="line 2"):
        parse_env_file(env_file)
