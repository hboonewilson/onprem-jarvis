"""Browser diagnostics into the bridge log, bounded per connection.

The protocol already limits `client.log` to short scalar fields. This adds the
bridge's own limits: only allowlisted field names reach the log, and a page
that floods is throttled rather than allowed to fill the disk.

It also stamps every line with **which client sent it**, from the identity the
connection gave in `hello` (v12). One user runs two clients against one
bridge, and until v12 the log could not tell the page from the plug-in: a
fault in one had to be matched to turns by wall-clock time and by asking the
user what they were holding (`docs/plans/active/plan-client-diagnostics.md`,
slice 4).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Final

from onprem_jarvis.core.observability import get_logger, log_fields
from onprem_jarvis.protocol import ClientLog, ClientLogLevel, HelloPayload

logger = get_logger(__name__)

#: Field names the browser may log. Anything else is dropped and counted, so a
#: new browser field is a deliberate bridge change, not a silent leak.
ALLOWED_FIELDS: Final = frozenset(
    {
        # The main control's resolved action (talk, send, interrupt, replay)
        # and whether the tap was refused: `web.ui.main.tapped`.
        "action",
        # Our own mute toggle, beside the track's `muted`. The two differ: a
        # track the client disabled reports `muted: false` while it delivers
        # digital silence (docs/tech-debt.md, 2026-11-29).
        "app_muted",
        # How many uploads went with a turn. Never a file's name: a name is
        # user content, and the bridge's own attachment logs leave it out too.
        "attachments",
        "bytes",
        # How long a typed message was. Never the message: that is the user's
        # content, and it is already in the turn's own transcript.
        "chars",
        "chunks",
        "code",
        "disabled",
        "error",
        "files",
        "final",
        "hides",
        "mime",
        "mode",
        "ms",
        "muted",
        # Whether a panel is open after the tap that toggled it.
        "open",
        "outcome",
        # What the microphone stream itself carried, in thousandths of full
        # scale (`web/core/level.js`). The one reading that separates a dead
        # stream from a recorder that drops good audio.
        "peak",
        "rms",
        "segment",
        "segments",
        "seq",
        "skills",
        "state",
        # Whether the shell's host is in the foreground: `web.ui.host.visibility.set`.
        "visible",
        "volume",
    }
)
#: What the connection's own identity is called on a log line, keyed by the
#: `HelloPayload` field it comes from. Every name is prefixed `client` and
#: **none is in `ALLOWED_FIELDS`**, so an event's own field of that name is
#: dropped before the stamp is applied and cannot shadow it; the stamp is then
#: applied last, so even a future allowlist entry could not win. A test
#: asserts the two sets stay disjoint.
_IDENTITY_KEYS: Final = {
    "client": "client",
    "client_version": "client_version",
    "host": "client_host",
    "os": "client_os",
}
#: The log-line names `_IDENTITY_KEYS` produces, for that test and for readers.
IDENTITY_FIELDS: Final = frozenset(_IDENTITY_KEYS.values())


def identity_fields(hello: HelloPayload) -> dict[str, str]:
    """What a connection's `hello` says about itself, as log-line fields.

    Args:
        hello: The connection's handshake.

    Returns:
        The identity under the names `IDENTITY_FIELDS` uses, with every field
        the client left out left out here too: an absent fact reads better as
        a missing field than as an empty one.
    """
    named = ((log_name, getattr(hello, field)) for field, log_name in _IDENTITY_KEYS.items())
    return {log_name: value for log_name, value in named if value is not None}


#: Events logged per window, per connection. One voice turn ships 8-10 events
#: on its own, and since every user action ships too (`web.ui.*` in
#: `web/core/diagnostics.js`) a busy minute of tapping reaches a few dozen. The
#: limit is here to stop a looping page filling the disk, not to pick which of
#: a working session's events are worth keeping.
MAX_EVENTS: Final = 120
WINDOW_S: Final = 60.0

_LEVELS: Final = {
    ClientLogLevel.INFO: logging.INFO,
    ClientLogLevel.WARN: logging.WARNING,
    ClientLogLevel.ERROR: logging.ERROR,
}


class ClientLogRelay:
    """Logs one connection's `client.log` events as `bridge.client.<event>`.

    Args:
        max_events: Events logged per window; the rest are dropped.
        window_s: Length of the rate-limit window.
        clock: Monotonic seconds, injectable for tests.
    """

    def __init__(
        self,
        *,
        max_events: int = MAX_EVENTS,
        window_s: float = WINDOW_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_events = max_events
        self._window_s = window_s
        self._clock = clock
        self._window_start = clock()
        self._count = 0
        self._identity: dict[str, str] = {}

    def identify(self, hello: HelloPayload) -> None:
        """Remember what this connection says it is, for every line it logs.

        Called on `hello`, so it costs one small dict per connection and
        nothing per event. A reconnect is a new connection and says so again.
        Nothing is logged here: `bridge.session.hello` already records the
        identity once, and this relay logs only what the client sends.

        Args:
            hello: The connection's handshake. Its identity fields are all
                optional; the ones it leaves out are left off the log line
                rather than logged as empty.
        """
        self._identity = identity_fields(hello)

    def record(self, message: ClientLog) -> None:
        """Log one browser event, unless this connection is over its limit."""
        if not self._admit():
            return
        payload = message.payload
        kept = {k: v for k, v in payload.fields.items() if k in ALLOWED_FIELDS}
        dropped = len(payload.fields) - len(kept)
        # The identity goes on last: an event's own field can never replace
        # the bridge's record of who sent it.
        extra = {**kept, **({"dropped_fields": dropped} if dropped else {}), **self._identity}
        logger.log(
            _LEVELS[payload.level],
            f"bridge.client.{payload.event}",
            extra=log_fields(turn=message.turn, **extra),
        )

    def _admit(self) -> bool:
        now = self._clock()
        if now - self._window_start >= self._window_s:
            self._window_start, self._count = now, 0
        self._count += 1
        if self._count == self._max_events + 1:
            logger.warning(
                "bridge.client.log.throttled",
                extra=log_fields(max_events=self._max_events, window_s=self._window_s),
            )
        return self._count <= self._max_events
