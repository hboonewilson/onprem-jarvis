"""The redaction gate: every string bound for the browser passes through here.

Agent replies and tool output can quote credentials verbatim, because the
underlying tools are often raw CLI. Redaction is a backstop, not a disclosure
policy: the bridge also never forwards tool arguments or results at all.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Final

from opentelemetry import metrics

from onprem_jarvis.core.observability import get_logger, log_fields

logger = get_logger(__name__)

REDACTED: Final = "[redacted]"

_SECRET_WORDS: Final = r"(?:password|passwd|secret|token|api[_-]?key|access[_-]?key)"

#: Whole-match replacements: the match itself is the secret.
_WHOLE: Final = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"\beyJ[\w-]+\.eyJ[\w-]+\.[\w-]+"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
)

#: Longest identifier text matched on either side of a secret word. Real names
#: (`my-service-api-key`, `DB_PASSWORD_FILE`) are far shorter.
_NAME_CHARS: Final = r"[\w-]{0,64}"
#: Start only where a name starts. Without this, every position inside a long
#: run of name characters is a fresh start that rescans the run: quadratic,
#: worse with repeated secret words, and redaction runs on the event loop.
_NAME_START: Final = r"(?<![\w-])"

#: Prefix-keeping replacements: group 1 is kept, the rest of the match dropped.
_KEEP_PREFIX: Final = (
    re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=-]+"),
    re.compile(
        rf"(?i)({_NAME_START}--?{_NAME_CHARS}{_SECRET_WORDS}{_NAME_CHARS}(?:\s+|=))[^\s\"']+"
    ),
    re.compile(
        rf"(?i)({_NAME_START}{_NAME_CHARS}{_SECRET_WORDS}{_NAME_CHARS}"
        rf"[\"']?\s*[:=]\s*[\"']?)[^\s\"',;]+"
    ),
)


class Redactor:
    """Removes secret-shaped substrings from text.

    Args:
        literals: Exact strings that must never leave, such as the configured
            gateway token. Blank entries are ignored.
    """

    def __init__(self, literals: Iterable[str] = ()) -> None:
        self._literals = tuple(s for s in (lit.strip() for lit in literals) if s)
        self._hits = metrics.get_meter(__name__).create_counter(
            "redaction.hits", description="Secret-shaped substrings removed before the browser"
        )

    def redact(self, text: str) -> str:
        """Return `text` with every recognised secret replaced by `REDACTED`."""
        hits = 0
        for literal in self._literals:
            hits += text.count(literal)
            text = text.replace(literal, REDACTED)
        for pattern in _WHOLE:
            text, count = pattern.subn(REDACTED, text)
            hits += count
        for pattern in _KEEP_PREFIX:
            text, count = pattern.subn(rf"\g<1>{REDACTED}", text)
            hits += count
        if hits:
            self._hits.add(hits)
            logger.info("bridge.redaction.applied", extra=log_fields(hits=hits))
        return text


#: Streaming stops past this many reply characters; `reply.final` carries the
#: rest. Spoken replies are a few hundred characters, and the whole reply is
#: re-redacted on every delta, so this also bounds that cost.
MAX_STREAMED_CHARS: Final = 8000

_LAST_WHITESPACE: Final = re.compile(r"\s(?=\S*\Z)")
_KEY_BEGIN: Final = "-----BEGIN"
_KEY_END: Final = re.compile(r"-----END [A-Z ]*PRIVATE KEY-----")


class StreamRedactor:
    """Redacts a reply that arrives in pieces, without releasing part of a secret.

    Redacting each piece alone misses any secret split across pieces. This
    redacts the whole reply so far, up to its last complete token, and releases
    only what is new. A private key block is held until its end marker arrives.

    Args:
        redactor: The gate to apply.
        max_chars: Reply length past which nothing more is released.
    """

    def __init__(self, redactor: Redactor, *, max_chars: int = MAX_STREAMED_CHARS) -> None:
        self._redactor = redactor
        self._max_chars = max_chars
        self._raw = ""
        self._released = ""
        self._holding = False

    def push(self, delta: str) -> str:
        """Add the next piece of the reply.

        Returns:
            Redacted text safe to show now, possibly empty.
        """
        self._raw += delta
        if self._holding:
            return ""
        if len(self._raw) > self._max_chars:
            return self._hold("length")
        safe = self._redactor.redact(self._raw[: _stable_end(self._raw)])
        if not safe.startswith(self._released):
            # Text already shown would change; show nothing more until final.
            return self._hold("unstable")
        new, self._released = safe[len(self._released) :], safe
        return new

    def _hold(self, reason: str) -> str:
        self._holding = True
        logger.info("bridge.redaction.stream.held", extra=log_fields(reason=reason))
        return ""


def _stable_end(text: str) -> int:
    """End of the prefix of `text` that later pieces cannot turn into a secret."""
    match = _LAST_WHITESPACE.search(text)
    end = match.end() if match else 0
    begin = text.rfind(_KEY_BEGIN, 0, end)
    if begin >= 0 and not _KEY_END.search(text, begin, end):
        return begin
    return end
