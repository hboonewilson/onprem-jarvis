"""`.env.example` and the rest of the tree may not drift apart.

Three directions are checked, because a stranger reads this file as the whole
configuration reference:

1. every variable `compose.yaml` interpolates is documented here;
2. every variable the bridge reads from its environment is documented here,
   or set for it by `compose.yaml`;
3. nothing is documented here that no CODE reads and no compose file sets.

The third was briefly relaxed to accept a mention in prose, because the
settings it guards (`BRIDGE_TRUST_PROXY`, `SPEECH_CLIENT*`) were documented
here while their code was still landing on another branch. That code has
landed, so the rule is strict again: prose is not evidence that a setting
exists. A README can describe a variable that was renamed a year ago, and
that is precisely the drift this file is supposed to catch.

Then the file itself: every key carries an explanation, no key ships a
credential, and no real hostname, path or account appears in it.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

import pytest
from denylist_rules import STRUCTURAL_RULES, Rule, parse_local_rules

from .test_compose_profiles import INTERPOLATION, SECRET_SHAPE

#: A line that defines a variable, whether live (`KEY=`) or shown commented
#: out (`#KEY=`) because it is optional.
_DEFINITION: Final = re.compile(r"\A#?\s*(?P<key>[A-Z][A-Z0-9_]*)=(?P<value>.*)\Z")
#: How the bridge reads one variable, in any of the shapes the config modules
#: use: `helper(env, "X")`, `env.get("X")`, `env["X"]`, `environ.get("X")`.
_LOOKUP: Final = re.compile(
    r"""(?:\(env,|env\.get\(|env\[|environ\.get\()\s*"([A-Z][A-Z0-9_]*)\""""
)
#: Where the bridge turns raw environment strings into its typed config.
#: Globbed, not listed: a new config module must widen this check by existing,
#: not by someone remembering. It was a list of four files until 2026-12-03,
#: and `config_speech.py` (5 settings) and `config_attachments.py` (3) were
#: outside it -- so a new speech or attachment setting could ship undocumented
#: with the suite green. All eight happened to be in `.env.example`, which was
#: luck.
#:
#: `src/onprem_jarvis/speech/` is deliberately excluded: the speech service
#: has its own `deploy/speech/speech.env.example`, not this file.
_CONFIG_GLOBS: Final = (
    "src/onprem_jarvis/bridge/*.py",
    "src/onprem_jarvis/core/*.py",
)
#: The compose file, which may set a variable for a service that is not the
#: bridge (ollama, speaches) and so never appears in the bridge's own config.
_MENTION_SOURCES: Final = ("compose.yaml",)

#: Every module that may read an environment variable, bridge and speech
#: service alike. Globbed rather than listed: a new config module should
#: widen this check automatically, not silently fall outside it.
_CODE_GLOB: Final = "src/**/*.py"
#: Shortest comment, in characters of prose, that counts as an explanation of
#: what a variable is and where its value comes from.
_MIN_COMMENT_CHARS: Final = 40
#: The gitignored literals — machine names, account handles — that have no
#: recognizable shape. Absent on a fresh clone; the structural rules still run.
#: See `tests/denylist-local.txt.example`.
_LOCAL_PATTERNS: Final = Path(__file__).resolve().parents[2] / "denylist-local.txt"


def _definitions(text: str) -> dict[str, str]:
    """Variable name -> the value shown, for every key the file defines."""
    found: dict[str, str] = {}
    for line in text.splitlines():
        match = _DEFINITION.match(line)
        if match is not None:
            found[match["key"]] = match["value"].strip()
    return found


def _comment_block_above(text: str, key: str) -> str:
    """The contiguous prose comment immediately above `key`'s definition."""
    lines = text.splitlines()
    index = next(
        i for i, line in enumerate(lines) if (m := _DEFINITION.match(line)) and m["key"] == key
    )
    prose: list[str] = []
    for line in reversed(lines[:index]):
        stripped = line.strip()
        if _DEFINITION.match(line):
            # Neighbouring variables share one explanation, e.g. FILES_ROOT_1
            # and FILES_ROOT_2; keep walking up to find it.
            continue
        if not stripped.startswith("#") or set(stripped) <= {"#", "-"}:
            break
        prose.append(stripped.lstrip("# "))
    return " ".join(reversed(prose))


@pytest.fixture(scope="session")
def documented(env_example_text: str) -> dict[str, str]:
    """Every variable `.env.example` defines, live or commented out."""
    return _definitions(env_example_text)


def test_env_example_exists_beside_the_compose_file(env_example_path: Path) -> None:
    assert env_example_path.is_file()


def test_every_variable_compose_interpolates_is_documented(
    compose_text: str, documented: dict[str, str]
) -> None:
    interpolated = {match["name"] for match in INTERPOLATION.finditer(compose_text)}

    assert interpolated <= set(documented), (
        f"compose.yaml reads {sorted(interpolated - set(documented))}, which .env.example "
        "does not mention. Add each one with a comment saying what it is."
    )


def _settings_the_bridge_reads(repo_root: Path) -> tuple[set[str], int]:
    """Every setting name the bridge and core modules look up.

    Args:
        repo_root: The repository root.

    Returns:
        The set of names, and how many modules were found to read one. The
        count is the non-vacuity tripwire: a glob that matches nothing would
        otherwise leave this gate green with nothing to compare.
    """
    found: set[str] = set()
    modules = 0
    for pattern in _CONFIG_GLOBS:
        for path in sorted(repo_root.glob(pattern)):
            names = set(_LOOKUP.findall(path.read_text(encoding="utf-8")))
            if names:
                modules += 1
                found |= names
    return found, modules


def test_every_variable_the_bridge_reads_is_documented_or_set_by_compose(
    repo_root: Path, documented: dict[str, str], services: dict[str, object]
) -> None:
    read, sources = _settings_the_bridge_reads(repo_root)
    assert sources >= 6, (
        f"Only {sources} modules under {_CONFIG_GLOBS} read a setting, where at\n"
        "least six do. The glob or the lookup pattern has stopped working, and\n"
        "this gate is now passing without checking much."
    )
    bridge = services["bridge"]
    assert isinstance(bridge, dict)
    environment = bridge.get("environment", {})
    assert isinstance(environment, dict)

    assert read <= set(documented) | set(environment), (
        f"The bridge reads {sorted(read - set(documented) - set(environment))} but nothing "
        "tells an operator about it. Document it in .env.example."
    )


def test_nothing_is_documented_that_no_code_reads(
    repo_root: Path, documented: dict[str, str]
) -> None:
    mentions = "\n".join(
        (repo_root / source).read_text(encoding="utf-8") for source in _MENTION_SOURCES
    )
    mentions += "\n".join(
        path.read_text(encoding="utf-8") for path in sorted(repo_root.glob(_CODE_GLOB))
    )
    stale = sorted(key for key in documented if key not in mentions)

    assert not stale, (
        f".env.example documents {stale}, which no module under src/ reads and compose.yaml "
        "does not set. A setting described only in prose is the drift this check exists to "
        "catch. Remove the stale entries, or point at the code that reads them."
    )


def test_every_documented_variable_has_an_explanation(
    env_example_text: str, documented: dict[str, str]
) -> None:
    thin = {
        key
        for key in documented
        if len(_comment_block_above(env_example_text, key)) < _MIN_COMMENT_CHARS
    }

    assert not thin, (
        f"These variables have no useful comment above them: {sorted(thin)}. Say what the "
        "value is and how the reader finds theirs."
    )


def test_no_documented_variable_ships_a_credential(documented: dict[str, str]) -> None:
    filled = {key: value for key, value in documented.items() if SECRET_SHAPE.search(key) and value}

    assert not filled, f"These secret-shaped keys have a value: {sorted(filled)}"


def _identifying_rules() -> tuple[Rule, ...]:
    """The repository-wide denylist rules, structural plus any local literals.

    Reusing `denylist_rules` rather than restating the patterns here keeps
    this check and the publication gate
    (`tests/unit/test_no_identifying_strings.py`) from drifting apart, and
    keeps the forbidden literals out of this file, which is itself published.

    Returns:
        Every rule available in this checkout.
    """
    if not _LOCAL_PATTERNS.exists():
        return STRUCTURAL_RULES
    return STRUCTURAL_RULES + parse_local_rules(_LOCAL_PATTERNS.read_text(encoding="utf-8"))


def test_no_real_hostname_path_or_account_appears(env_example_text: str) -> None:
    # `<machine>.<your-tailnet>.ts.net` is the shape, not an address, and the
    # rules permit it: only a concrete host under a real tailnet label fires.
    hits = sorted(
        {
            match.group(0)
            for rule in _identifying_rules()
            for match in rule.pattern.finditer(env_example_text)
            if not rule.permits(match)
        }
    )

    assert not hits, f".env.example names something real: {hits}. Use a placeholder."


def test_the_shipped_defaults_are_the_demo_profile(documented: dict[str, str]) -> None:
    # `cp .env.example .env`, set one login, `--profile demo up`: that is the
    # ten-minute path, and it only works if the defaults are the demo's.
    assert documented["AGENT_BACKEND"] == "echo"
    assert documented["BRIDGE_ALLOWED_USERS"] == "", "the one value a reader must fill in"
    # The demo's stub answers this project's own speech contract, so the demo
    # is `jarvis` mode pointed at loopback, not an OpenAI-compatible server.
    assert documented["SPEECH_CLIENT"] == "jarvis"
    assert documented["STT_URL"].startswith("http://127.0.0.1:8090/")
    assert documented["TTS_URL"].startswith("http://127.0.0.1:8090/")


def test_the_only_required_value_is_blank_and_the_rest_have_defaults(
    env_example_text: str, documented: dict[str, str]
) -> None:
    # Anything left live (uncommented) is something the reader meets on their
    # first run, so the list is kept deliberately short.
    live = {
        match["key"]
        for line in env_example_text.splitlines()
        if (match := _DEFINITION.match(line)) and not line.lstrip().startswith("#")
    }

    assert live == {
        "BRIDGE_TRUST_PROXY",
        "BRIDGE_ALLOWED_USERS",
        "BRIDGE_PORT",
        "AGENT_BACKEND",
        "SPEECH_CLIENT",
        "STT_URL",
        "TTS_URL",
    }
    assert set(live) <= set(documented)


def test_the_only_trusted_front_end_is_tailscale_serve(documented: dict[str, str]) -> None:
    # The bridge authenticates by an identity header, which is worth exactly
    # as much as whatever set it. `tailscale serve` is the only front end
    # that overwrites a client-supplied one, so it is the only value this
    # file may ship, and shipping anything else would be a forgery waiting to
    # happen rather than a convenience.
    assert documented["BRIDGE_TRUST_PROXY"] == "tailscale"
