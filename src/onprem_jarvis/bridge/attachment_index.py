"""Which uploads this bridge is holding, whose they are, and which are done.

The store (`attachment_store`) owns the bytes and the policy; this owns the
bookkeeping. Keeping them apart puts every "that is not an upload of yours"
answer in one place, beside the only structure that could know.

The index is deliberately **in memory**. Nothing on disk says whose an upload
is, so a bridge that was killed mid-session cannot reach what it left, and the
store sweeps the root at startup rather than trusting the last run.
"""

from __future__ import annotations

from onprem_jarvis.bridge.attachment_records import Upload
from onprem_jarvis.core.exceptions import ProtocolError


class AttachmentIndex:
    """The uploads in flight and the ones stored, by id."""

    def __init__(self) -> None:
        self._uploads: dict[str, Upload] = {}

    def add(self, upload: Upload) -> None:
        """Start tracking `upload`."""
        self._uploads[upload.id] = upload

    def drop(self, upload_id: str) -> None:
        """Stop tracking the upload `upload_id` names, if it is tracked."""
        self._uploads.pop(upload_id, None)

    def clear(self) -> None:
        """Forget every upload."""
        self._uploads.clear()

    def arriving(self, upload_id: str) -> Upload:
        """The upload `upload_id` names, which must still be open.

        Raises:
            ProtocolError: It is unknown, or has already been stored.
        """
        upload = self._uploads.get(upload_id)
        if upload is None:
            raise ProtocolError(
                f"Attachment {upload_id} is not one this bridge is holding. Offer the file "
                f"again with attachment.offer."
            )
        if upload.done:
            raise ProtocolError(f"Attachment {upload_id} has already been stored.")
        return upload

    def stored(self, session: str, upload_id: str) -> Upload:
        """The finished upload `upload_id` names, in `session`.

        An id from another session is as good as unknown, so a page left open
        on a conversation the user has since ended cannot reach into it.

        Raises:
            ProtocolError: It is unknown, another session's, or still arriving.
        """
        upload = self._uploads.get(upload_id)
        if upload is None or upload.session != session:
            raise ProtocolError(
                f"Attachment {upload_id} is not one this bridge is holding for this session. "
                f"Upload the file again."
            )
        if not upload.done:
            raise ProtocolError(
                f"Attachment {upload_id} is still arriving. Wait for attachment.stored before "
                f"starting the turn."
            )
        return upload

    def named(self, session: str, upload_id: str) -> Upload | None:
        """The finished upload `upload_id` names, or None rather than an error.

        For a turn record, which outlives the files it names: a chip with no
        name beats a record that cannot be sent at all.
        """
        upload = self._uploads.get(upload_id)
        if upload is None or not upload.done or upload.session != session:
            return None
        return upload

    def of_session(self, session: str) -> list[Upload]:
        """Every upload of `session`, finished or not."""
        return [upload for upload in self._uploads.values() if upload.session == session]

    def open_count(self) -> int:
        """How many uploads are still arriving."""
        return sum(1 for upload in self._uploads.values() if not upload.done)

    def held_bytes(self) -> int:
        """What the store holds or is expecting, so an offer can be refused.

        An upload still arriving counts for what it declared, not for what has
        landed: a client cannot win room by offering everything at once.
        """
        return sum(max(upload.written, upload.declared_bytes) for upload in self._uploads.values())
