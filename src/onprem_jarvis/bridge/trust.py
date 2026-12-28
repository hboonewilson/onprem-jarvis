"""The bridge's trust boundary: who may front it, and where it may listen.

The bridge authenticates a request by the identity header its front end sets
(`Tailscale-User-Login`). A header is only as trustworthy as the thing that
set it, so two things are parsed here and nowhere else: which front end the
operator says is in front (`BRIDGE_TRUST_PROXY`, trusting none by default),
and whether an address is reachable from another machine.
"""

from __future__ import annotations

import ipaddress
from enum import StrEnum

from onprem_jarvis.core.exceptions import ConfigError

#: Hostnames that always resolve to the loopback interface.
_LOOPBACK_NAMES = frozenset({"localhost"})


class TrustedProxy(StrEnum):
    """The front end whose identity header the bridge believes.

    Attributes:
        NONE: Nothing is trusted; every request needing an identity is
            refused. The default, because an untrusted front end that sets
            the header is indistinguishable from the real one.
        TAILSCALE: `tailscale serve` is in front. It replaces any
            client-supplied `Tailscale-User-Login` with the tailnet identity
            it authenticated, so the header can be believed.
    """

    NONE = "none"
    TAILSCALE = "tailscale"


def parse_trust_proxy(raw: str) -> TrustedProxy:
    """Read `BRIDGE_TRUST_PROXY`.

    Args:
        raw: The variable's value; blank or absent means trust nothing.

    Returns:
        The front end to believe.

    Raises:
        ConfigError: The value names something other than a front end this
            bridge knows how to trust.
    """
    value = raw.strip().casefold()
    if not value:
        return TrustedProxy.NONE
    try:
        return TrustedProxy(value)
    except ValueError as error:
        allowed = ", ".join(sorted(proxy.value for proxy in TrustedProxy))
        raise ConfigError(
            f"BRIDGE_TRUST_PROXY must be one of: {allowed}. Only `tailscale serve` may front "
            "this bridge, because only it replaces a client-supplied Tailscale-User-Login "
            "header. Put tailscale serve in front and set BRIDGE_TRUST_PROXY=tailscale."
        ) from error


def is_loopback(host: str) -> bool:
    """Whether a bind address can only be reached from this machine.

    Args:
        host: An address or hostname to bind, e.g. `127.0.0.1` or `0.0.0.0`.

    Returns:
        True for the loopback interface, False for anything a second machine
        could connect to, including a hostname this cannot prove is local.
    """
    if host.casefold() in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
