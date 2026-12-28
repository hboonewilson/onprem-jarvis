"""One connection's uploads: offer, chunks, stored, and every refusal.

The exchange is the contract (docs/design/design-client-protocol.md): the
bridge answers an offer on its declared size alone, issues the id, and
answers `attachment.stored` once the bytes are written.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from onprem_jarvis.bridge.attachment_limits import AttachmentLimits
from onprem_jarvis.bridge.attachment_store import AttachmentStore
from onprem_jarvis.bridge.attachment_uploads import AttachmentUploads
from onprem_jarvis.core.exceptions import ProtocolError
from onprem_jarvis.protocol import (
    AttachmentHeader,
    AttachmentOffer,
    AttachmentOfferPayload,
    MessageType,
)

SESSION = "voice-1"


class FakeChannel:
    """`BrowserChannel`'s `send`, recording what the page would have seen."""

    def __init__(self) -> None:
        self.sent: list[object] = []

    async def send(self, message: object) -> None:
        self.sent.append(message)


class FakeSessions:
    """`VoiceSessions.current`, which scopes every upload."""

    def __init__(self, key: str = SESSION) -> None:
        self.current = key


def rig(tmp_path: Path, **limits: int) -> tuple[AttachmentUploads, FakeChannel, AttachmentStore]:
    ids = iter(f"id{n:06d}" for n in range(1, 100))
    store = AttachmentStore(
        tmp_path / "a",
        limits=AttachmentLimits(**limits) if limits else AttachmentLimits(),
        new_id=lambda: next(ids),
    )
    channel = FakeChannel()
    return AttachmentUploads(store, channel, sessions=FakeSessions()), channel, store


def take_offer(uploads: AttachmentUploads, message: AttachmentOffer) -> None:
    """`AttachmentUploads.offer`, from a synchronous test.

    Nothing here keeps state across the loop, so a loop per call is simpler
    than an async test plugin the repo does not have.
    """
    asyncio.run(uploads.offer(message))


def take_chunk(uploads: AttachmentUploads, header: AttachmentHeader, payload: bytes) -> None:
    """`AttachmentUploads.receive`, from a synchronous test."""
    asyncio.run(uploads.receive(header, payload))


def offer(name: str = "notes.md", declared: int = 7, ref: str = "r1") -> AttachmentOffer:
    return AttachmentOffer(
        payload=AttachmentOfferPayload(ref=ref, name=name, bytes=declared, mime="text/markdown")
    )


def send_file(
    uploads: AttachmentUploads, channel: FakeChannel, data: bytes, name: str = "notes.md"
) -> str:
    """One whole file, offered and sent in a single chunk."""
    take_offer(uploads, offer(name=name, declared=len(data)))
    upload_id = str(channel.sent[-1].payload.id)  # type: ignore[attr-defined]
    take_chunk(uploads, AttachmentHeader(id=upload_id, seq=0, final=True), data)
    return upload_id


def test_an_offer_is_answered_with_an_id_and_a_chunk_size(tmp_path: Path) -> None:
    uploads, channel, _ = rig(tmp_path)

    take_offer(uploads, offer())

    [answer] = channel.sent
    assert answer.type is MessageType.ATTACHMENT_ACCEPTED
    assert answer.payload.ref == "r1"
    assert answer.payload.id == "id000001"
    assert answer.payload.chunk_bytes > 0


def test_the_last_chunk_is_answered_with_what_was_stored(tmp_path: Path) -> None:
    uploads, channel, store = rig(tmp_path)

    send_file(uploads, channel, b"# hello")

    stored = channel.sent[-1]
    assert stored.type is MessageType.ATTACHMENT_STORED
    assert (stored.payload.id, stored.payload.name, stored.payload.bytes) == (
        "id000001",
        "notes.md",
        7,
    )
    assert store.resolve(SESSION, ["id000001"])[0].read_bytes() == b"# hello"


def test_a_chunk_that_is_not_the_last_is_not_answered(tmp_path: Path) -> None:
    """Progress is the client's own count of what it has sent; a frame per
    chunk would be a frame per 256 KiB for no information."""
    uploads, channel, _ = rig(tmp_path)
    take_offer(uploads, offer(declared=6))

    take_chunk(uploads, AttachmentHeader(id="id000001", seq=0), b"abc")

    assert len(channel.sent) == 1


def test_the_stored_name_is_the_sanitised_one(tmp_path: Path) -> None:
    uploads, channel, _ = rig(tmp_path)

    send_file(uploads, channel, b"x", name="../../etc/passwd")

    assert channel.sent[-1].payload.name == "passwd"


def test_a_file_over_the_limit_is_refused_with_an_error_frame(tmp_path: Path) -> None:
    """A refusal is the user's business, not a protocol defect: the client
    shows the message, and the connection carries on."""
    uploads, channel, _ = rig(tmp_path, max_bytes=4)

    take_offer(uploads, offer(declared=100))

    [refusal] = channel.sent
    assert refusal.type is MessageType.ATTACHMENT_REFUSED
    assert refusal.payload.ref == "r1", "the client knows the file by its own token"
    assert "100 bytes" in refusal.payload.message


def test_a_refused_offer_leaves_nothing_to_send_chunks_for(tmp_path: Path) -> None:
    uploads, _, _ = rig(tmp_path, max_bytes=4)
    take_offer(uploads, offer(declared=100))

    with pytest.raises(ProtocolError):
        take_chunk(uploads, AttachmentHeader(id="id000001", seq=0, final=True), b"x")


def test_an_upload_that_outgrew_its_offer_is_refused_and_dropped(tmp_path: Path) -> None:
    uploads, channel, _ = rig(tmp_path, max_bytes=4)
    take_offer(uploads, offer(declared=1))

    take_chunk(uploads, AttachmentHeader(id="id000001", seq=0), b"x" * 9)

    refusal = channel.sent[-1]
    assert refusal.type is MessageType.ATTACHMENT_REFUSED
    # Part way through sending, the client has an id -- but the chip it must
    # mark is the one it made with its own ref.
    assert refusal.payload.ref == "r1"


def test_a_chunk_for_an_unknown_upload_is_a_protocol_error(tmp_path: Path) -> None:
    """Unlike a refusal: nothing the user did produces this."""
    uploads, _, _ = rig(tmp_path)

    with pytest.raises(ProtocolError, match="not one this bridge"):
        take_chunk(uploads, AttachmentHeader(id="id999999", seq=0), b"x")


def test_a_chunk_out_of_order_is_a_protocol_error(tmp_path: Path) -> None:
    uploads, _, _ = rig(tmp_path)
    take_offer(uploads, offer(declared=6))
    take_chunk(uploads, AttachmentHeader(id="id000001", seq=0), b"abc")

    with pytest.raises(ProtocolError, match="out of order"):
        take_chunk(uploads, AttachmentHeader(id="id000001", seq=2), b"ghi")


def test_an_upload_belongs_to_the_session_that_was_current_when_it_was_offered(
    tmp_path: Path,
) -> None:
    """End session rotates the key; an upload must not follow it into the new
    conversation, because End session deletes the old one's files."""
    uploads, channel, store = rig(tmp_path)
    sessions = FakeSessions()
    uploads = AttachmentUploads(store, channel, sessions=sessions)
    send_file(uploads, channel, b"x")

    sessions.current = "voice-2"

    assert store.named("voice-2", ["id000001"]) == ()
    assert store.named(SESSION, ["id000001"])[0][1] == "notes.md"


def test_nothing_about_the_file_itself_is_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A file name is user content. The log gets its id, its size and the
    length of its name, which is enough to debug a failed upload."""
    uploads, channel, _ = rig(tmp_path)

    with caplog.at_level("INFO"):
        send_file(uploads, channel, b"secrets", name="my-salary-2026.pdf")

    stored = [r for r in caplog.records if r.msg == "bridge.attachment.stored"]
    assert stored, "a stored upload must be logged, or a failed one cannot be traced"
    fields = vars(stored[0])
    assert fields["attachment"] == "id000001"
    assert fields["bytes"] == 7
    assert fields["name_chars"] == len("my-salary-2026.pdf")
    # Every field of every attachment log line, not just this one.
    attachments = [r for r in caplog.records if r.msg.startswith("bridge.attachment.")]
    for record in attachments:
        assert "my-salary" not in str(vars(record)), record.msg


def test_a_refusal_with_no_ref_left_to_name_is_logged_and_dropped(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A frame the client cannot attribute to a chip is worse than none: it
    would have to guess which upload died. Reaching this needs a chunk for an
    upload whose offer this connection never saw, which the store refuses
    first, so it is a guard rather than a path."""
    uploads, channel, store = rig(tmp_path, max_bytes=4)
    accepted = store.offer(SESSION, name="elsewhere.bin", declared_bytes=1)

    with caplog.at_level("INFO"):
        take_chunk(uploads, AttachmentHeader(id=accepted.id, seq=0), b"x" * 9)

    assert channel.sent == []
    refused = [r for r in caplog.records if r.msg == "bridge.attachment.refused"]
    assert [vars(r)["named"] for r in refused] == [False]


def test_an_upload_stored_leaves_no_ref_behind(tmp_path: Path) -> None:
    """The refs are per connection and must not grow for its lifetime."""
    uploads, channel, _ = rig(tmp_path)

    send_file(uploads, channel, b"x")

    assert uploads._refs == {}
