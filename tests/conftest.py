"""Markers shared by the whole suite.

`pyproject.toml` runs pytest with `--strict-markers`, so a marker has to be
registered before it can be used. `docker` is registered here rather than
there because the compose quickstart tests own it and `pyproject.toml` is not
theirs to edit.
"""

from __future__ import annotations

import pytest


def pytest_configure(config: pytest.Config) -> None:
    """Register the markers used outside `tests/unit/`."""
    config.addinivalue_line(
        "markers",
        "docker: starts real containers; opt in with JARVIS_DEMO_IT=1 and a Docker daemon",
    )
