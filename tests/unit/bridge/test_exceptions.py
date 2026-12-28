"""Tests for the bridge exception hierarchy."""

from __future__ import annotations

import pytest

from onprem_jarvis.bridge.exceptions import (
    BrowserDisconnectedError,
    GatewayCapabilityError,
    GatewayConnectionError,
    GatewayError,
    GatewayRequestError,
    SpeechClientError,
    SynthesisError,
    TranscriptionError,
)
from onprem_jarvis.core.exceptions import JarvisError, UpstreamError


@pytest.mark.parametrize(
    "error_type",
    [
        GatewayError,
        GatewayCapabilityError,
        GatewayConnectionError,
        GatewayRequestError,
        SpeechClientError,
        TranscriptionError,
        SynthesisError,
    ],
)
def test_bridge_errors_are_upstream_errors(error_type: type[Exception]) -> None:
    assert issubclass(error_type, UpstreamError)


def test_gateway_request_error_carries_code_and_retryable() -> None:
    error = GatewayRequestError("chat.send", code="FORBIDDEN", message="no", retryable=True)

    assert (error.method, error.code, error.retryable) == ("chat.send", "FORBIDDEN", True)
    assert "chat.send" in str(error)
    assert "FORBIDDEN" in str(error)


def test_browser_disconnected_is_a_jarvis_error_not_upstream() -> None:
    assert issubclass(BrowserDisconnectedError, JarvisError)
    assert not issubclass(BrowserDisconnectedError, UpstreamError)
