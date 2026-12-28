"""Every dependency is pinned by version and hash, and the base image by digest.

The bridge holds the gateway's operator token, so what it installs must not
drift between builds (review finding #11). `pyproject.toml` keeps ranges; the
locks in `requirements/` pin what is actually installed. Regenerate them with
`scripts/lock-deps.sh`.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*")


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _declared(*extras: str) -> set[str]:
    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())["project"]
    specs = list(project["dependencies"])
    for extra in extras:
        specs += project["optional-dependencies"][extra]
    return {_normalize(match.group(0)) for spec in specs if (match := _NAME.match(spec))}


def _pinned(lock: str) -> dict[str, str]:
    text = (REPO_ROOT / "requirements" / lock).read_text()
    entries = re.findall(r"^([A-Za-z0-9._-]+)==(\S+)((?:\s*\\\n\s+--hash=sha256:\w+)+)", text, re.M)
    return {_normalize(name): version for name, version, _hashes in entries}


@pytest.mark.parametrize(
    ("lock", "extras"),
    [("bridge.lock", ("bridge",)), ("host.lock", ("speech", "bridge", "dev"))],
)
def test_every_declared_dependency_is_pinned_with_hashes(lock: str, extras: tuple[str]) -> None:
    missing = _declared(*extras) - set(_pinned(lock))

    assert not missing, f"Not pinned with hashes in requirements/{lock}: {sorted(missing)}"


def test_bridge_image_is_pinned_by_digest_and_installs_from_the_lock() -> None:
    dockerfile = (REPO_ROOT / "deploy" / "bridge" / "Dockerfile").read_text()

    assert re.search(r"^FROM python:[\d.]+-slim@sha256:[0-9a-f]{64}$", dockerfile, re.M)
    assert "--require-hashes -r requirements/bridge.lock" in dockerfile
