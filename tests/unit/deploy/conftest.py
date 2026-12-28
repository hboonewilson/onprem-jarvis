"""Shared reading of the deployment files these tests assert against.

Reading the repository's own `compose.yaml` and `.env.example` is the point of
these tests: they exist so the quickstart cannot drift from the files a
stranger actually runs. That is the one place `AGENTS.md`'s "no real
filesystem" rule does not apply, as with
`tests/unit/test_no_hardcoded_home_paths.py`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from deploy.mini_yaml import Yaml, load

#: The repository root: tests/unit/deploy/conftest.py -> ../../..
_REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """The repository root, which every deployment path is relative to."""
    return _REPO_ROOT


@pytest.fixture(scope="session")
def compose_path(repo_root: Path) -> Path:
    """The one compose file, where a stranger finds it with no `-f` flag."""
    return repo_root / "compose.yaml"


@pytest.fixture(scope="session")
def legacy_compose_path(repo_root: Path) -> Path:
    """Where the compose file used to live; it now forwards to the root one."""
    return repo_root / "deploy" / "bridge" / "compose.yaml"


@pytest.fixture(scope="session")
def env_example_path(repo_root: Path) -> Path:
    """The documented template for `.env`."""
    return repo_root / ".env.example"


@pytest.fixture(scope="session")
def compose_text(compose_path: Path) -> str:
    """The root `compose.yaml` exactly as written."""
    return compose_path.read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def compose(compose_text: str) -> dict[str, Yaml]:
    """The root `compose.yaml`, parsed."""
    document = load(compose_text)
    assert isinstance(document, dict), "compose.yaml is not a mapping"
    return document


@pytest.fixture(scope="session")
def services(compose: dict[str, Yaml]) -> dict[str, dict[str, Yaml]]:
    """The root `compose.yaml`'s services, by name."""
    declared = compose.get("services")
    assert isinstance(declared, dict), "compose.yaml has no services mapping"
    return {name: body for name, body in declared.items() if isinstance(body, dict)}


@pytest.fixture(scope="session")
def env_example_text(env_example_path: Path) -> str:
    """The root `.env.example` exactly as written."""
    return env_example_path.read_text(encoding="utf-8")
