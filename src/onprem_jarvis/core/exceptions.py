"""Base exception types shared by every Jarvis module.

Each module defines its own specific exceptions in its own `exceptions.py` and
inherits from `JarvisError`, so a caller can catch everything this project
raises without catching unrelated library errors.
"""

from __future__ import annotations


class JarvisError(Exception):
    """Base class for every error raised by this project.

    Error messages should say what happened, with what input, and what to try
    next. A future agent reads them as instructions.
    """


class ConfigError(JarvisError):
    """Configuration is missing, malformed, or still set to a placeholder."""


class ProtocolError(JarvisError):
    """A wire message violated the protocol contract."""


class ProtocolVersionError(ProtocolError):
    """The peer speaks a different protocol version than this process.

    Told apart from a malformed frame because the remedy differs: a mismatch
    is fixed by reloading the stale side, not by correcting the sender. The
    envelope pins the version, so a mismatch fails validation before any
    handler runs; this is what carries the peer's version out to a caller that
    wants to say something useful about it.

    Args:
        peer_version: The version the peer declared, or None if it did not
            declare one this process could read.
        our_version: The version this process speaks.
    """

    def __init__(self, peer_version: int | None, our_version: int) -> None:
        super().__init__(
            f"Peer speaks protocol v{peer_version}; this process speaks "
            f"v{our_version}. Reload the page to get the matching client."
        )
        self.peer_version = peer_version
        self.our_version = our_version


class UpstreamError(JarvisError):
    """A service this process depends on failed or was unreachable."""


class OperationTimeoutError(JarvisError):
    """An operation did not complete within its configured budget."""
