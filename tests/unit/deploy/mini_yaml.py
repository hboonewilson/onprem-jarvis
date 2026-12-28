"""A YAML subset loader, so the compose tests need no third-party parser.

The repository deliberately has no YAML dependency (`AGENTS.md`: ask before
adding one), but `compose.yaml` is the contract the quickstart rests on and it
has to be asserted against, not eyeballed. This reads the subset that
`compose.yaml` is written in and nothing else:

- block mappings and block sequences, nested by indentation;
- plain scalars, `true`/`false`/`null`, and one layer of matching quotes;
- whole-line `#` comments and blank lines.

It does **not** understand flow style (`[a, b]`, `{a: b}`), anchors,
multi-line scalars, documents, or inline comments, and raises `MiniYamlError`
rather than guessing. `tests/unit/deploy/test_compose_profiles.py` cross-checks
the result against `docker compose config` when Docker is available, so a
misparse here cannot quietly pass as a green test forever.
"""

from __future__ import annotations

import re
from typing import Final, TypeAlias

#: Everything this loader can return.
Yaml: TypeAlias = "str | bool | dict[str, Yaml] | list[Yaml] | None"

#: `key:` at end of line, or `key: value`. The space is what keeps a value
#: such as `127.0.0.1:${PORT}` or `image:tag` from being read as a mapping.
_ENTRY: Final = re.compile(r"\A(?P<key>[^\s:#][^:]*):(?: (?P<value>.*))?\Z")
#: Two spaces: the indent a sequence item's own mapping starts at.
_SEQUENCE_INDENT: Final = 2


class MiniYamlError(ValueError):
    """The input used YAML this loader does not implement."""


def load(text: str) -> Yaml:
    """Parse `text`, which must be in the subset described in this module.

    Args:
        text: The whole file.

    Returns:
        Nested dicts, lists and scalars; `None` for an empty document.

    Raises:
        MiniYamlError: A line is outside the supported subset, or the
            indentation does not nest.
    """
    tokens = _tokens(text)
    if not tokens:
        return None
    value, end = _block(tokens, 0, tokens[0][0])
    if end != len(tokens):
        raise MiniYamlError(f"Line {end + 1} is indented less than the document: {tokens[end][1]}")
    return value


def _tokens(text: str) -> list[tuple[int, str]]:
    """Strip blanks and comments; return (indent, content) per useful line."""
    tokens: list[tuple[int, str]] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        if "\t" in raw[:indent]:
            raise MiniYamlError(f"Line {number} is indented with a tab.")
        tokens.append((indent, stripped))
    return tokens


def _block(tokens: list[tuple[int, str]], pos: int, indent: int) -> tuple[Yaml, int]:
    """Parse the mapping or sequence whose entries all sit at `indent`."""
    if tokens[pos][1].startswith("-"):
        return _sequence(tokens, pos, indent)
    return _mapping(tokens, pos, indent)


def _mapping(tokens: list[tuple[int, str]], pos: int, indent: int) -> tuple[Yaml, int]:
    """Parse `key: value` entries at `indent` until the block ends."""
    result: dict[str, Yaml] = {}
    while pos < len(tokens) and tokens[pos][0] >= indent:
        line_indent, content = tokens[pos]
        if line_indent > indent:
            raise MiniYamlError(f"Unexpected extra indentation before: {content}")
        match = _ENTRY.match(content)
        if match is None:
            raise MiniYamlError(f"Not a mapping entry, and not in the supported subset: {content}")
        result[match["key"].strip()], pos = _value(tokens, pos + 1, indent, match["value"])
    return result, pos


def _sequence(tokens: list[tuple[int, str]], pos: int, indent: int) -> tuple[Yaml, int]:
    """Parse `- item` entries at `indent` until the block ends."""
    items: list[Yaml] = []
    while pos < len(tokens) and tokens[pos][0] >= indent:
        line_indent, content = tokens[pos]
        if line_indent > indent or not content.startswith("-"):
            raise MiniYamlError(f"Expected a sequence item at indent {indent}, got: {content}")
        rest = content[1:].strip()
        if _ENTRY.match(rest) is None:
            item, pos = _scalar(rest), pos + 1
        else:
            # `- key: value`: the item is a mapping starting two columns in.
            nested = [(indent + _SEQUENCE_INDENT, rest), *tokens[pos + 1 :]]
            item, consumed = _mapping(nested, 0, indent + _SEQUENCE_INDENT)
            pos += consumed
        items.append(item)
    return items, pos


def _value(
    tokens: list[tuple[int, str]], pos: int, indent: int, inline: str | None
) -> tuple[Yaml, int]:
    """The value of a mapping entry: inline, a nested block, or `None`."""
    if inline is not None and inline.strip():
        return _scalar(inline), pos
    if pos < len(tokens) and tokens[pos][0] > indent:
        return _block(tokens, pos, tokens[pos][0])
    return None, pos


def _scalar(raw: str) -> str | bool | None:
    """One plain or singly-quoted scalar."""
    text = raw.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    if text in ("~", "null", ""):
        return None
    if text in ("true", "false"):
        return text == "true"
    # Flow style would otherwise be read as the string "[a, b]", which is a
    # misparse that looks like a value. Refuse it instead.
    if text[0] in "[{":
        raise MiniYamlError(f"Flow style is not in the supported subset: {text}")
    return text
