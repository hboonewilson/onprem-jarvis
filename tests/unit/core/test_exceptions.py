"""Behavior of the shared exception hierarchy."""

from __future__ import annotations

import pytest

from onprem_jarvis.core.exceptions import (
    ConfigError,
    JarvisError,
    OperationTimeoutError,
    ProtocolError,
    UpstreamError,
)


@pytest.mark.parametrize(
    "error_type",
    [ConfigError, ProtocolError, UpstreamError, OperationTimeoutError],
)
def test_every_error_subclasses_jarvis_error(error_type: type[JarvisError]) -> None:
    """A caller can catch JarvisError to catch everything this project raises."""
    with pytest.raises(JarvisError):
        raise error_type("boom")


def test_jarvis_error_preserves_message() -> None:
    """Messages are instructions for the next reader, so they must survive."""
    error = ConfigError("RELAY_SECRET is unset; generate one with scripts/gen-secret.sh")
    assert "generate one" in str(error)
