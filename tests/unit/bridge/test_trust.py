"""Behavior of the bridge's trust boundary: who may front it, where it listens."""

from __future__ import annotations

import pytest

from onprem_jarvis.bridge.trust import TrustedProxy, is_loopback, parse_trust_proxy
from onprem_jarvis.core.exceptions import ConfigError


def test_an_unset_trust_proxy_trusts_nothing() -> None:
    """The identity header is forgeable, so trusting it must be deliberate."""
    assert parse_trust_proxy("") is TrustedProxy.NONE


@pytest.mark.parametrize("raw", ["tailscale", " tailscale ", "Tailscale"])
def test_tailscale_is_the_one_front_that_can_be_trusted(raw: str) -> None:
    assert parse_trust_proxy(raw) is TrustedProxy.TAILSCALE


def test_none_can_be_said_out_loud() -> None:
    assert parse_trust_proxy("none") is TrustedProxy.NONE


@pytest.mark.parametrize("raw", ["nginx", "caddy", "true", "1"])
def test_any_other_front_is_refused_naming_the_variable(raw: str) -> None:
    with pytest.raises(ConfigError, match="BRIDGE_TRUST_PROXY"):
        parse_trust_proxy(raw)


@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.53", "::1", "localhost", "LOCALHOST"])
def test_loopback_hosts_are_loopback(host: str) -> None:
    assert is_loopback(host) is True


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "::", "gpu-host.tailnet.ts.net", ""])
def test_anything_reachable_from_another_machine_is_not_loopback(host: str) -> None:
    assert is_loopback(host) is False
