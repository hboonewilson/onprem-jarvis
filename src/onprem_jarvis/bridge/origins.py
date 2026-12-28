"""The browser origins, besides the bridge's own, that may open `/ws`.

A page served by the bridge connects from the bridge's own origin. An app that
embeds a web view connects from the app's origin instead: Obsidian sends
`app://obsidian.md` on desktop, `capacitor://localhost` on iOS and
`http://localhost` on Android. `BRIDGE_ALLOWED_ORIGINS` names those, exactly;
the tailnet user check still applies to them.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from onprem_jarvis.core.exceptions import ConfigError


def normalize_origin(origin: str) -> str | None:
    """`origin` as `scheme://host[:port]` in lower case, or None if it is not one.

    `null`, a bare host and anything with a path, query or fragment are not
    origins, so they can never match one.
    """
    parts = urlsplit(origin.strip().removesuffix("/"))
    if not parts.scheme or not parts.netloc or parts.path or parts.query or parts.fragment:
        return None
    if "@" in parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}".lower()


def parse_origins(raw: str) -> frozenset[str]:
    """Parse `BRIDGE_ALLOWED_ORIGINS`: comma-separated origins, none when blank.

    Raises:
        ConfigError: An entry is not a bare origin. A wildcard is refused too:
            the agent behind `/ws` has shell tools.
    """
    origins = set()
    for entry in (part.strip() for part in raw.split(",")):
        if not entry:
            continue
        origin = normalize_origin(entry)
        if origin is None:
            raise ConfigError(
                "BRIDGE_ALLOWED_ORIGINS must list origins as scheme://host[:port], separated "
                "by commas, e.g. app://obsidian.md,capacitor://localhost. No wildcards or paths."
            )
        origins.add(origin)
    return frozenset(origins)
