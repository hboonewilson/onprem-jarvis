"""Files a client uploaded, on disk for the agent to read.

An attachment is not a reference. A reference (`file_roots`) is a path the
agent already has and reads live; an attachment is a copy this bridge holds,
which is the only thing that works from a phone, where nothing the user owns
has a path on the agent's machine (docs/plans/completed/plan-attachments.md).

Three things here are load-bearing:

- **The id is the client's whole say in which file a chunk is.** It is issued
  here, scoped to the session, and resolved here, so no client-supplied path
  reaches this module and there is nothing to traverse.
- **The `<id>/` folder**, not the name, is what makes a collision or an escape
  impossible (`attachment_files`, `attachment_names`).
- **The index is in memory** (`attachment_index`). A bridge that was killed
  mid-session knows nothing about the files it left, so `sweep()` clears the
  root at startup rather than trusting the last run.

Nothing here opens, sniffs or executes a file: it writes bytes and hands over
a path.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from onprem_jarvis.bridge.attachment_files import (
    clear,
    ensure_root,
    make_folder,
    open_closed,
    remove,
)
from onprem_jarvis.bridge.attachment_index import AttachmentIndex
from onprem_jarvis.bridge.attachment_limits import (
    CHUNK_BYTES,
    AttachmentLimits,
    check_chunk,
    check_offer,
    check_turn,
)
from onprem_jarvis.bridge.attachment_names import safe_name
from onprem_jarvis.bridge.attachment_records import (
    Accepted,
    StoredAttachment,
    Upload,
)
from onprem_jarvis.bridge.attachment_records import (
    new_id as default_id,
)
from onprem_jarvis.bridge.exceptions import AttachmentRefusedError
from onprem_jarvis.core.exceptions import ProtocolError
from onprem_jarvis.core.observability import get_logger, log_fields, traced

logger = get_logger(__name__)


class AttachmentStore:
    """The files clients have uploaded to this bridge.

    Args:
        root: Where the files go. Created closed if absent (`attachment_files`
            owns the modes); it must be readable by the agent, at the path the
            agent reads.
        limits: What the store will take.
        new_id: Supplies upload ids; injected so tests can read them.

    Raises:
        OSError: The root could not be created.
    """

    def __init__(
        self,
        root: Path,
        *,
        limits: AttachmentLimits | None = None,
        new_id: Callable[[], str] = default_id,
    ) -> None:
        self._root = root
        self._limits = limits or AttachmentLimits()
        self._new_id = new_id
        self._index = AttachmentIndex()
        ensure_root(root)

    @property
    def root(self) -> Path:
        """Where the files are, for a runbook to point at."""
        return self._root

    @traced
    def sweep(self) -> int:
        """Delete everything in the root, and forget every upload.

        Called at startup: the index is in memory, so files from an earlier
        run are unreachable and must not be left to accumulate.

        Returns:
            How many entries were removed.
        """
        removed = clear(self._root)
        self._index.clear()
        if removed:
            logger.info("bridge.attachment.swept", extra=log_fields(entries=removed))
        return removed

    @traced
    def offer(self, session: str, *, name: str, declared_bytes: int) -> Accepted:
        """Take a file, or say why not, before any of it is sent.

        Args:
            session: The conversation the upload belongs to.
            name: What the user calls the file; never used as a path.
            declared_bytes: How large the client says it is.

        Returns:
            The id every binary frame for it must carry, and the chunk size.

        Raises:
            AttachmentRefusedError: It is over a limit, or there is no room.
        """
        check_offer(
            self._limits,
            declared=declared_bytes,
            open_now=self._index.open_count(),
            held=self._index.held_bytes(),
        )
        upload_id = self._new_id()
        path = make_folder(self._root, upload_id) / safe_name(name)
        handle = open_closed(path)
        self._index.add(
            Upload(
                id=upload_id,
                session=session,
                name=path.name,
                declared_bytes=declared_bytes,
                path=path,
                handle=handle,
            )
        )
        logger.info(
            "bridge.attachment.offered",
            # Never the file's name: it is user content and can carry anything.
            extra=log_fields(
                attachment=upload_id, declared_bytes=declared_bytes, name_chars=len(path.name)
            ),
        )
        return Accepted(id=upload_id, chunk_bytes=CHUNK_BYTES)

    @traced
    def write(self, upload_id: str, seq: int, payload: bytes) -> None:
        """Append one chunk of `upload_id`.

        Args:
            upload_id: The upload, as this bridge issued it.
            seq: The chunk's position, which must be the next one expected.
            payload: The bytes.

        Raises:
            ProtocolError: No such upload, it already finished, or the chunk
                is out of order. A WebSocket delivers frames in order, so an
                out-of-order chunk is a defect or a forgery, not something to
                buffer 25 MB of memory for.
            AttachmentRefusedError: The upload is larger than it declared and is
                over the per-file limit. It is dropped.
        """
        upload = self._index.arriving(upload_id)
        if seq != upload.next_seq:
            raise ProtocolError(
                f"Attachment chunk {seq} arrived out of order; {upload.next_seq} was expected."
            )
        try:
            check_chunk(self._limits, written=upload.written, arriving=len(payload))
        except AttachmentRefusedError:
            self._drop(upload)
            raise
        assert upload.handle is not None  # `_arriving` refuses a finished upload
        upload.handle.write(payload)
        upload.written += len(payload)
        upload.next_seq += 1

    @traced
    def finish(self, upload_id: str, *, final_seq: int) -> StoredAttachment:
        """Close `upload_id` and report what was stored.

        Args:
            upload_id: The upload, as this bridge issued it.
            final_seq: The seq the client marked final.

        Returns:
            The complete upload, with the path the agent will read.

        Raises:
            ProtocolError: No such upload, or chunks are still missing.
        """
        upload = self._index.arriving(upload_id)
        if upload.next_seq != final_seq + 1:
            raise ProtocolError(
                f"Attachment {upload_id} is incomplete: {upload.next_seq} chunks arrived and the "
                f"final one was {final_seq}."
            )
        assert upload.handle is not None  # `_arriving` refuses a finished upload
        upload.handle.close()
        upload.handle = None
        upload.done = True
        logger.info(
            "bridge.attachment.stored",
            extra=log_fields(
                attachment=upload_id, bytes=upload.written, name_chars=len(upload.name)
            ),
        )
        return StoredAttachment(
            id=upload.id, name=upload.name, bytes=upload.written, path=upload.path
        )

    @traced
    def resolve(self, session: str, ids: Sequence[str]) -> tuple[Path, ...]:
        """The paths for `ids`, in the order given, for one turn.

        Args:
            session: The conversation the turn belongs to. An id from another
                session is as good as unknown.
            ids: Attachment ids from `turn.begin`'s `context.attachments`.

        Returns:
            One path per id, in the order given.

        Raises:
            ProtocolError: An id is unknown, from another session, or still
                arriving.
            AttachmentRefusedError: The turn's attachments are too large together.
        """
        uploads = [self._index.stored(session, one) for one in ids]
        total = sum(upload.written for upload in uploads)
        check_turn(self._limits, count=len(uploads), total=total)
        return tuple(upload.path for upload in uploads)

    def named(self, session: str, ids: Iterable[str]) -> tuple[tuple[str, str, int], ...]:
        """What each of `ids` is called, for a turn record.

        Ids this store no longer holds are skipped: a record outlives the
        files it names, and a chip with no name is better than a record that
        cannot be sent at all.

        Args:
            session: The conversation the turn belongs to.
            ids: Attachment ids.

        Returns:
            `(id, name, bytes)` per id still held, finished and this session's.
        """
        found = (self._index.named(session, one) for one in ids)
        return tuple((up.id, up.name, up.written) for up in found if up is not None)

    @traced
    def forget_session(self, session: str) -> None:
        """Delete every upload of `session`, finished or not.

        Called on End session: the conversation they belonged to is over, so
        the files have no reason to stay on the machine.
        """
        gone = self._index.of_session(session)
        for upload in gone:
            self._drop(upload)
        if gone:
            logger.info(
                "bridge.attachment.session.cleared", extra=log_fields(attachments=len(gone))
            )

    def _drop(self, upload: Upload) -> None:
        """Forget an upload and delete whatever of it reached the disk."""
        if upload.handle is not None:
            upload.handle.close()
            upload.handle = None
        remove(upload.path.parent)
        self._index.drop(upload.id)
