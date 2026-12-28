"""The rules that define an identifying string, for the denylist test.

`test_no_identifying_strings.py` scans the tree; this module says what counts
as a leak. The two are separate so the scanner can exempt the rule
definitions from its own scan without exempting the test that reports them.

**The rules here are structural, not literal.** A denylist that spells out the
strings it forbids publishes them itself, in a file destined for the public
repository. So each rule describes the *shape* of a leak — any `*.ts.net`
host, any `/home/<someone>/`, any address outside a documentation domain —
and names no real instance. Classes with no shape (machine names, account
handles) come from `tests/denylist-local.txt`, which is gitignored.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

#: Tailnet labels that are plainly placeholders rather than someone's tailnet.
ALLOWED_TAILNET_LABELS = frozenset({"example", "tailnet", "your-tailnet"})
#: Home directory owners that name no one: CI, and documentation placeholders.
ALLOWED_HOME_USERS = frozenset({"runner", "user", "you", "youruser"})
#: Mail domains reserved for documentation (RFC 2606).
ALLOWED_EMAIL_DOMAINS = frozenset(
    {"example.com", "example.net", "example.org", "example", "invalid", "test", "localhost"}
)
ALLOWED_EMAIL_SUFFIXES = (".example", ".invalid", ".test", "noreply.github.com")
ALLOWED_EMAIL_LOCAL_PARTS = frozenset({"noreply", "no-reply", "donotreply"})


def _always_denied(match: re.Match[str]) -> bool:
    """Deny every match. The default for rules that carry no allowlist.

    Args:
        match: The match under consideration, ignored.

    Returns:
        False, always: nothing is permitted.
    """
    del match
    return False


@dataclass(frozen=True)
class Rule:
    """One class of identifying string, matched by shape.

    Args:
        name: Short identifier printed with every hit, e.g. `tailnet.host`.
        pattern: The compiled regex that recognizes the class.
        hint: What to do about a hit, written as an instruction.
        permits: Returns True for a match that is a known placeholder.
    """

    name: str
    pattern: re.Pattern[str]
    hint: str
    permits: Callable[[re.Match[str]], bool] = field(default=_always_denied)


def _allowed_tailnet(match: re.Match[str]) -> bool:
    """Whether a `*.ts.net` host names a placeholder tailnet.

    Args:
        match: A `tailnet.host` match, with a `tailnet` group.

    Returns:
        True if the tailnet label is a documented placeholder.
    """
    return match.group("tailnet").lower() in ALLOWED_TAILNET_LABELS


def _allowed_home(match: re.Match[str]) -> bool:
    """Whether a `/home/<user>` path names no real account.

    Args:
        match: A `home.path` match, with a `user` group.

    Returns:
        True if the owner is CI or a documentation placeholder.
    """
    return match.group("user").lower() in ALLOWED_HOME_USERS


def _allowed_email(match: re.Match[str]) -> bool:
    """Whether an address is at a documentation domain or a noreply mailbox.

    Args:
        match: An `email.personal` match, with `local` and `domain` groups.

    Returns:
        True if the address cannot belong to a real person.
    """
    if match.group("local").lower() in ALLOWED_EMAIL_LOCAL_PARTS:
        return True
    domain = match.group("domain").lower()
    return domain in ALLOWED_EMAIL_DOMAINS or domain.endswith(ALLOWED_EMAIL_SUFFIXES)


STRUCTURAL_RULES: tuple[Rule, ...] = (
    Rule(
        name="tailnet.host",
        pattern=re.compile(r"\b[\w-]+\.(?P<tailnet>[\w-]+)\.ts\.net\b"),
        hint=(
            "A tailnet hostname names the author's network and machine. Use "
            f"one of {sorted(ALLOWED_TAILNET_LABELS)} as the tailnet label, "
            "and a role (bridge, speech) as the host."
        ),
        permits=_allowed_tailnet,
    ),
    Rule(
        name="tailnet.name",
        pattern=re.compile(r"\btaild[0-9a-f]{4,}\b"),
        hint="This is a real Tailscale-assigned tailnet name. Replace it with a placeholder.",
    ),
    Rule(
        name="home.path",
        pattern=re.compile(r"/home/(?P<user>[A-Za-z0-9._-]+)"),
        hint=(
            "An absolute home directory names its owner and breaks for "
            "everyone else. Derive it from $HOME, or use a placeholder."
        ),
        permits=_allowed_home,
    ),
    Rule(
        name="email.personal",
        pattern=re.compile(
            r"\b(?P<local>[A-Za-z0-9._%+-]+)@(?P<domain>[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b"
        ),
        hint="Use an RFC 2606 example domain (example.com) or a noreply address.",
        permits=_allowed_email,
    ),
    Rule(
        name="repo.self_url",
        pattern=re.compile(
            r"github\.com/[A-Za-z0-9._-]+/(project-|onprem-)?jarvis\b", re.IGNORECASE
        ),
        hint=(
            "A clone URL for this project under a personal account leaks the "
            "handle and the old name. Point at the public repository."
        ),
    ),
    Rule(
        name="repo.private_note",
        pattern=re.compile(r"\(private\)|#\s*private repo"),
        hint=(
            "Wording that describes this repository as private belongs to the "
            "private archive, not to the published tree."
        ),
    ),
)

LOCAL_HINT = "A literal from tests/denylist-local.txt. Replace it with a generic role or name."


def parse_local_rules(text: str) -> tuple[Rule, ...]:
    """Parse the gitignored pattern file into rules.

    Each non-empty, non-`#` line is `name: regex`, or a bare regex filed
    under `literal`. Matching is case-insensitive; a pattern that must not be
    can scope the flag off itself, as `\\b(?-i:Name)\\b`.

    Args:
        text: The file's contents.

    Returns:
        One rule per pattern line, in file order.
    """
    rules: list[Rule] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        name, separator, pattern = stripped.partition(": ")
        if not separator:
            name, pattern = "literal", stripped
        rules.append(
            Rule(name=f"local.{name}", pattern=re.compile(pattern, re.IGNORECASE), hint=LOCAL_HINT)
        )
    return tuple(rules)
