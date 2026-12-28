"""The service <-> worker wire format: one JSON object per line.

Stdlib only: both interpreters import it. Paths and text travel as files; the
only user content on the pipe is in replies: a transcript, and each segment's
text for captions.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Final, TypeVar


class Op(StrEnum):
    """What a request asks the worker to do."""

    PING = "ping"
    TRANSCRIBE = "transcribe"
    SYNTHESIZE = "synthesize"
    #: Stop the request with this id, between synthesis units.
    CANCEL = "cancel"


class Event(StrEnum):
    """A reply that is not a request's final answer."""

    #: Sent once, with no id, when both models are loaded.
    READY = "ready"
    #: One unit's file of a `segments` synthesis is written.
    SEGMENT = "segment"


class ReplyError(StrEnum):
    """Why a request's final reply is not `ok`."""

    CANCELLED = "cancelled"
    FAILED = "failed"


#: The `synthesize` parameter `segments` value asking for one file per unit.
SEGMENTS_ON: Final = "1"

_E = TypeVar("_E", bound=StrEnum)


def segment_path(output_path: Path, index: int) -> Path:
    """Where a `segments` synthesis writes unit `index`: beside `output_path`, numbered."""
    return output_path.with_suffix(f".{index}{output_path.suffix}")


class WorkerProtocolError(ValueError):
    """A line that is not a valid request or reply."""


@dataclass(frozen=True)
class Request:
    """One request to the worker. `cancel` names the id of the request to stop."""

    id: int
    op: Op
    params: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Reply:
    """One reply from the worker; `id` is None for the `ready` event.

    A `segments` synthesis also sends `Event.SEGMENT` replies for its own id,
    one per unit file written, before its final reply.

    Attributes:
        segment: The unit's index, on an `Event.SEGMENT` reply.
        error: Why, when `ok` is false.
        detail: The exception type name of a failure, never its message.
        fatal: The worker is exiting after this reply (a CUDA fault).
    """

    id: int | None
    ok: bool
    event: Event | None = None
    segment: int | None = None
    text: str | None = None
    error: ReplyError | None = None
    detail: str | None = None
    fatal: bool = False
    diagnostics: Mapping[str, float] = field(default_factory=dict)


def encode_request(request: Request) -> str:
    """Render a request as one line, without the newline."""
    return json.dumps({"id": request.id, "op": request.op, **request.params})


def decode_request(line: str) -> Request:
    """Parse and validate one request line.

    Raises:
        WorkerProtocolError: The line is not a request this worker understands.
    """
    body = _object(line)
    request_id, op = body.pop("id", None), body.pop("op", None)
    if not _is_id(request_id):
        raise WorkerProtocolError(f"Request id must be a non-negative integer, got {request_id!r}.")
    kind = _member(Op, op, "op")
    if not all(isinstance(value, str) for value in body.values()):
        raise WorkerProtocolError(f"Request {kind} parameters must be strings.")
    return Request(request_id, kind, body)


def encode_reply(reply: Reply) -> str:
    """Render a reply as one line, without the newline. Unset fields are omitted."""
    body: dict[str, Any] = {"id": reply.id, "ok": reply.ok}
    optional = {
        "event": reply.event,
        "segment": reply.segment,
        "text": reply.text,
        "error": reply.error,
    }
    body.update({key: value for key, value in optional.items() if value is not None})
    if reply.detail is not None:
        body["detail"] = reply.detail
    if reply.fatal:
        body["fatal"] = True
    if reply.diagnostics:
        body["diagnostics"] = dict(reply.diagnostics)
    return json.dumps(body)


def decode_reply(line: str) -> Reply:
    """Parse and validate one reply line.

    Raises:
        WorkerProtocolError: The line is not a reply.
    """
    body = _object(line)
    reply_id, ok = body.get("id", "missing"), body.get("ok")
    if not (reply_id is None or _is_id(reply_id)) or not isinstance(ok, bool):
        raise WorkerProtocolError("A reply needs an integer or null `id` and a boolean `ok`.")
    strings = {key: body.get(key) for key in ("event", "text", "error", "detail")}
    if not all(value is None or isinstance(value, str) for value in strings.values()):
        raise WorkerProtocolError("Reply event, text, error and detail must be strings.")
    fatal, diagnostics = body.get("fatal", False), body.get("diagnostics", {})
    if not isinstance(fatal, bool) or not _is_diagnostics(diagnostics):
        raise WorkerProtocolError("Reply `fatal` must be a boolean and `diagnostics` numbers.")
    segment = body.get("segment")
    if not (segment is None or _is_id(segment)):
        raise WorkerProtocolError(f"Reply segment must be a non-negative integer, got {segment!r}.")
    event, error = strings["event"], strings["error"]
    return Reply(
        reply_id,
        ok,
        event=None if event is None else _member(Event, event, "event"),
        segment=segment,
        text=strings["text"],
        error=None if error is None else _member(ReplyError, error, "error"),
        detail=strings["detail"],
        fatal=fatal,
        diagnostics={key: float(value) for key, value in diagnostics.items()},
    )


def _member(kind: type[_E], value: object, name: str) -> _E:
    """`value` as a member of `kind`, or a protocol error naming the choices."""
    for member in kind:
        if member.value == value:
            return member
    choices = ", ".join(member.value for member in kind)
    raise WorkerProtocolError(f"Unknown {name} {value!r}; expected one of {choices}.")


def _object(line: str) -> dict[str, Any]:
    try:
        body = json.loads(line)
    except ValueError as error:
        raise WorkerProtocolError(f"Not JSON: {error}") from error
    if not isinstance(body, dict):
        raise WorkerProtocolError("A protocol line must be a JSON object.")
    return body


def _is_id(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_diagnostics(value: object) -> bool:
    return isinstance(value, dict) and all(
        isinstance(v, int | float) and not isinstance(v, bool) for v in value.values()
    )
