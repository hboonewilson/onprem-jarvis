"""Exceptions raised by the latency tooling."""

from __future__ import annotations

from onprem_jarvis.core.exceptions import JarvisError, UpstreamError


class DriverError(UpstreamError):
    """The bridge refused the session or broke the protocol."""


class PlaybackTimingError(JarvisError, ValueError):
    """Playback timings or the playback rate are not usable.

    A `ValueError` too, as callers that validate input already catch that.
    """
