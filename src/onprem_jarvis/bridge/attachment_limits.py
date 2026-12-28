"""What the attachment store will take, and how it says no.

Every limit is checked here so each refusal reads the same way: what was
asked for, what the limit is, and which variable raises it. A client that is
refused shows the message to the user, so it has to be an instruction rather
than a code.

The per-file limit is checked twice on purpose. `check_offer` reads the size
the client *declared*, before a byte is buffered anywhere — the lesson of
`onprem_jarvis.speech.body_limit`, where a limit applied after the buffer had
already spent the disk it was meant to protect. `check_chunk` then holds the
running total, because a declared size is a pre-check and not the check.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from onprem_jarvis.bridge.exceptions import AttachmentRefusedError

#: One file. Large enough for a photo, a slide deck or a long PDF.
DEFAULT_MAX_BYTES: Final = 25 * 1024 * 1024
#: One turn's attachments together.
DEFAULT_MAX_TURN_BYTES: Final = 50 * 1024 * 1024
#: Everything the store holds at once, finished or not.
DEFAULT_MAX_STORE_BYTES: Final = 500 * 1024 * 1024
#: Uploads offered but not finished, at one time.
DEFAULT_MAX_OPEN: Final = 10
#: The largest payload one binary frame may carry. Told to the client, so it
#: never has to guess a size it would be refused frame by frame for.
CHUNK_BYTES: Final = 256 * 1024


@dataclass(frozen=True)
class AttachmentLimits:
    """What the store will take.

    Attributes:
        max_bytes: One file.
        max_turn_bytes: One turn's attachments together.
        max_store_bytes: Everything held at once.
        max_open: Uploads offered but not finished, at one time.
    """

    max_bytes: int = DEFAULT_MAX_BYTES
    max_turn_bytes: int = DEFAULT_MAX_TURN_BYTES
    max_store_bytes: int = DEFAULT_MAX_STORE_BYTES
    max_open: int = DEFAULT_MAX_OPEN


def check_offer(limits: AttachmentLimits, *, declared: int, open_now: int, held: int) -> None:
    """Whether a file may be offered at all.

    Args:
        limits: What this store will take.
        declared: How large the client says the file is.
        open_now: Uploads already arriving.
        held: Bytes the store holds or is expecting.

    Raises:
        AttachmentRefusedError: Over a limit, with what to do about it.
    """
    if declared > limits.max_bytes:
        raise AttachmentRefusedError(
            f"That file is {declared} bytes, over this bridge's {limits.max_bytes} byte limit "
            f"for one attachment. Send a smaller file, or raise "
            f"BRIDGE_MAX_ATTACHMENT_BYTES on the bridge."
        )
    if open_now >= limits.max_open:
        raise AttachmentRefusedError(
            f"This bridge takes {limits.max_open} uploads at once and that many are already "
            f"arriving. Wait for one to finish, or remove it, and try again."
        )
    if held + declared > limits.max_store_bytes:
        raise AttachmentRefusedError(
            f"This bridge holds {held} bytes of attachments and has no room for {declared} "
            f"more within its {limits.max_store_bytes} byte limit. End the session to clear "
            f"them, or raise BRIDGE_MAX_ATTACHMENT_STORE_BYTES."
        )


def check_chunk(limits: AttachmentLimits, *, written: int, arriving: int) -> None:
    """Whether the next chunk still fits inside the per-file limit.

    Args:
        limits: What this store will take.
        written: Bytes already on disk for this upload.
        arriving: Bytes in the chunk.

    Raises:
        AttachmentRefusedError: The upload is larger than it declared and is over
            the limit. The caller drops it.
    """
    if written + arriving > limits.max_bytes:
        raise AttachmentRefusedError(
            f"That upload is over this bridge's {limits.max_bytes} byte limit for one "
            f"attachment, whatever its offer said. It has been dropped; send a smaller file."
        )


def check_turn(limits: AttachmentLimits, *, count: int, total: int) -> None:
    """Whether one turn may carry that much.

    Args:
        limits: What this store will take.
        count: How many attachments the turn carries.
        total: Their size together.

    Raises:
        AttachmentRefusedError: Over the per-turn limit.
    """
    if total > limits.max_turn_bytes:
        raise AttachmentRefusedError(
            f"Those {count} attachments are {total} bytes together, over this bridge's "
            f"{limits.max_turn_bytes} byte limit for one turn. Send fewer at a time."
        )
