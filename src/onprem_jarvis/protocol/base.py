"""What every message shares: the payload base, and how a validation failure reads."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, ValidationError


class Payload(BaseModel):
    """Base for payloads: unknown fields are rejected, not silently dropped."""

    model_config = ConfigDict(extra="forbid", frozen=True)


def first_problem(error: ValidationError) -> str:
    """The first thing pydantic objected to and where, e.g. `Field required at turn`."""
    first = error.errors()[0]
    where = ".".join(str(part) for part in first.get("loc", ()))
    return f"{first.get('msg', 'unknown')} at {where}"
