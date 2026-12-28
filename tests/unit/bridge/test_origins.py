"""Tests for the extra browser origins allowed to open `/ws`."""

from __future__ import annotations

import pytest

from onprem_jarvis.bridge.origins import normalize_origin, parse_origins
from onprem_jarvis.core.exceptions import ConfigError

#: Obsidian's origins: desktop, iOS and Android.
OBSIDIAN = "app://obsidian.md,capacitor://localhost,http://localhost"


def test_unset_allows_no_extra_origin() -> None:
    assert parse_origins("") == frozenset()


def test_obsidians_origins_parse_as_given() -> None:
    assert parse_origins(OBSIDIAN) == {
        "app://obsidian.md",
        "capacitor://localhost",
        "http://localhost",
    }


def test_origins_are_compared_case_blind_without_a_trailing_slash() -> None:
    assert parse_origins(" APP://Obsidian.md/ , ,http://localhost:8000 ") == {
        "app://obsidian.md",
        "http://localhost:8000",
    }


@pytest.mark.parametrize(
    "raw",
    ["*", "null", "obsidian.md", "app://obsidian.md/plugins", "https://a.example?x=1", "app://"],
)
def test_anything_but_a_bare_origin_is_refused_naming_the_variable(raw: str) -> None:
    with pytest.raises(ConfigError, match="BRIDGE_ALLOWED_ORIGINS") as error:
        parse_origins(raw)
    assert "scheme://host" in str(error.value)


@pytest.mark.parametrize(
    ("origin", "expected"),
    [
        ("app://obsidian.md", "app://obsidian.md"),
        ("CAPACITOR://LocalHost", "capacitor://localhost"),
        ("null", None),
        ("https://a.example/path", None),
        ("https://user@a.example", None),
        ("", None),
    ],
)
def test_normalize_origin_gives_the_comparable_form_or_none(
    origin: str, expected: str | None
) -> None:
    assert normalize_origin(origin) == expected
