"""The protocol contract's field lists must match the payload models.

`docs/design/design-client-protocol.md` is the public contract every client
speaks. Its two frame tables name each payload's fields, and a client is built
from those names: a field the document omits is a field a client never sends,
and a field it invents is a frame the bridge refuses with `extra="forbid"`.

The other documentation gates check mechanical facts about names and paths.
This one checks a *meaning*: that the contract still describes the models in
`onprem_jarvis.protocol`. Measured on 2026-12-01, before this gate existed,
the table had drifted twice without failing anything — `hello.ack` had gained
`max_attachment_bytes` and the turn record had gained `attachments`, and the
document listed neither. Both are fields a reconnecting client reads.

Only the instruction is checked. A record may quote an older frame shape;
that is what makes it a record (`doc_claims.py`).
"""

from __future__ import annotations

import re
from typing import Final

from doc_claims import REPO_ROOT, lines
from pydantic import BaseModel

from onprem_jarvis.protocol import messages

#: The contract, relative to the repository root.
DOCUMENT: Final = "docs/design/design-client-protocol.md"

#: A table row whose first cell is a backticked message type.
_TYPE_CELL: Final = re.compile(r"^`([a-z][a-z.]*)`$")

#: A cell separator the document has not escaped. The payload cell writes a
#: union as `"text"\|"voice"`, so an escaped pipe is not a cell boundary.
_CELL: Final = re.compile(r"(?<!\\)\|")

#: Payload fields the document is allowed to leave out of a row, with the
#: reason. Empty on purpose: a row that cannot list a field is a row that
#: needs rewording, not an exemption.
TOLERATED_OMISSIONS: Final[dict[str, frozenset[str]]] = {}


def payload_models() -> dict[str, type[BaseModel]]:
    """Every control message type, with the payload model it carries.

    Returns:
        The wire value of each `type` (`hello`, `turn.begin`, …) mapped to its
        payload class, read from the envelopes in
        `onprem_jarvis.protocol.messages`.
    """
    found: dict[str, type[BaseModel]] = {}
    for candidate in vars(messages).values():
        if not (isinstance(candidate, type) and issubclass(candidate, BaseModel)):
            continue
        type_field = candidate.model_fields.get("type")
        payload_field = candidate.model_fields.get("payload")
        if type_field is None or payload_field is None:
            continue
        model = payload_field.annotation
        if isinstance(model, type) and issubclass(model, BaseModel):
            found[str(type_field.default)] = model
    return found


def _split_fields(body: str) -> list[str]:
    """The names in a brace-delimited field list, nesting ignored.

    Args:
        body: The text between the outermost braces, e.g.
            `mode: "text"\\|"voice", text?, context: {skills: [name]}`.

    Returns:
        One name per top-level entry, with the optional marker removed.
    """
    parts: list[str] = []
    depth, start = 0, 0
    for index, character in enumerate(body):
        if character in "{[":
            depth += 1
        elif character in "}]":
            depth -= 1
        elif character == "," and depth == 0:
            parts.append(body[start:index])
            start = index + 1
    parts.append(body[start:])
    named = (part.split(":", 1)[0].strip().removesuffix("?").strip("`") for part in parts)
    return [name for name in named if name]


def documented_frames() -> dict[str, list[str]]:
    """Each message type the contract tabulates, with the fields it lists.

    Returns:
        The wire value of `type` mapped to the field names in its payload
        cell, in reading order. A `{}` payload maps to an empty list.
    """
    frames: dict[str, list[str]] = {}
    for line in lines(DOCUMENT):
        cells = [cell.strip() for cell in _CELL.split(line)]
        if len(cells) < 4:
            continue
        found = _TYPE_CELL.match(cells[1])
        payload = cells[2].strip("`")
        if found is None or not (payload.startswith("{") and payload.endswith("}")):
            continue
        frames[found.group(1)] = _split_fields(payload[1:-1])
    return frames


def test_every_documented_frame_lists_its_payloads_real_fields() -> None:
    frames, models = documented_frames(), payload_models()
    wrong: list[str] = []
    for message_type, documented in sorted(frames.items()):
        model = models.get(message_type)
        if model is None:
            continue  # The next test reports an unknown type.
        actual = set(model.model_fields)
        allowed = TOLERATED_OMISSIONS.get(message_type, frozenset())
        missing = actual - set(documented) - allowed
        invented = set(documented) - actual
        if missing or invented:
            wrong.append(
                f"{message_type} ({model.__name__}): "
                f"missing {sorted(missing)}, invented {sorted(invented)}"
            )

    assert not wrong, (
        f"{DOCUMENT} is the contract a client is built from, and these rows no\n"
        "longer match the payload models in onprem_jarvis.protocol. A missing\n"
        "field is one no client sends; an invented one is a frame the bridge\n"
        "refuses. Correct the row, or the model:\n" + "\n".join(wrong)
    )


def test_every_message_type_has_a_row_in_the_contract() -> None:
    frames, models = documented_frames(), payload_models()
    undocumented = sorted(set(models) - set(frames))
    unknown = sorted(set(frames) - set(models))

    assert not undocumented and not unknown, (
        f"{DOCUMENT} must tabulate every control message and no others.\n"
        f"Logged by the code but absent from the tables: {undocumented}.\n"
        f"Tabulated but not a message type: {unknown}."
    )


def test_the_gate_still_has_frames_to_check() -> None:
    """A broken extractor would pass both gates in silence."""
    frames = documented_frames()
    fields = sum(len(names) for names in frames.values())

    assert len(frames) >= 20 and fields >= 40, (
        f"Found {len(frames)} frames and {fields} fields in {DOCUMENT}, where\n"
        "about 23 and 50 are expected. The row extractor has stopped working\n"
        "and this gate is now passing without checking anything."
    )


def test_the_contract_document_is_tracked() -> None:
    """The gate names a real file, so a rename cannot make it vacuous."""
    assert (REPO_ROOT / DOCUMENT).is_file(), f"{DOCUMENT} is gone; point this gate at its new path."
