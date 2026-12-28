"""The YAML subset loader must parse what `compose.yaml` uses, and refuse more.

Every compose assertion in this directory rests on this loader, so it is
tested on its own before it is trusted. The cross-check against the real
`docker compose config` lives in `test_compose_profiles.py`.
"""

from __future__ import annotations

import pytest

from deploy.mini_yaml import MiniYamlError, load


def test_load_empty_document_returns_none() -> None:
    assert load("\n# only a comment\n\n") is None


def test_load_nested_mapping_returns_nested_dicts() -> None:
    text = "services:\n  bridge:\n    image: onprem-jarvis-bridge:local\n"

    assert load(text) == {"services": {"bridge": {"image": "onprem-jarvis-bridge:local"}}}


def test_load_value_containing_a_colon_is_not_split() -> None:
    # `image:tag` and `host:port` are the shapes that break a naive split.
    text = "environment:\n  OLLAMA_HOST: 127.0.0.1:${OLLAMA_PORT:-11434}\n"

    assert load(text) == {"environment": {"OLLAMA_HOST": "127.0.0.1:${OLLAMA_PORT:-11434}"}}


def test_load_block_sequence_of_scalars_returns_a_list() -> None:
    text = "profiles:\n  - demo\n  - local\n"

    assert load(text) == {"profiles": ["demo", "local"]}


def test_load_sequence_of_mappings_returns_a_list_of_dicts() -> None:
    text = "env_file:\n  - path: .env\n    required: false\n  - path: other/.env\n"

    assert load(text) == {"env_file": [{"path": ".env", "required": False}, {"path": "other/.env"}]}


def test_load_key_with_no_value_and_no_children_is_none() -> None:
    text = "volumes:\n  bridge-state:\n  ollama-models:\n"

    assert load(text) == {"volumes": {"bridge-state": None, "ollama-models": None}}


def test_load_quoted_scalar_loses_its_quotes() -> None:
    assert load('command: "8090"\n') == {"command": "8090"}


def test_load_tab_indentation_is_refused() -> None:
    with pytest.raises(MiniYamlError, match="tab"):
        load("services:\n\tbridge: x\n")


def test_load_bare_scalar_line_is_refused_rather_than_guessed() -> None:
    with pytest.raises(MiniYamlError, match="supported subset"):
        load("profiles:\n  - demo\nbroken\n")


def test_load_flow_style_is_refused_rather_than_read_as_a_string() -> None:
    with pytest.raises(MiniYamlError, match="Flow style"):
        load("profiles: [demo, local]\n")


def test_load_unexpected_extra_indentation_is_refused() -> None:
    with pytest.raises(MiniYamlError, match="indentation"):
        load("a: 1\n  b: 2\n")
