"""The attachment control messages, and what a turn carries them as.

Bytes are refused on their declared size before any of them move, so the
exchange is offer -> accepted -> binary frames -> stored. These tests are
about that contract, not about the store behind it.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from onprem_jarvis.core.exceptions import ProtocolError, ProtocolVersionError
from onprem_jarvis.protocol import (
    MAX_TURN_ATTACHMENTS,
    AttachmentAccepted,
    AttachmentAcceptedPayload,
    AttachmentInfo,
    AttachmentOffer,
    AttachmentOfferPayload,
    AttachmentStored,
    AttachmentStoredPayload,
    MessageType,
    TurnBegin,
    TurnBeginPayload,
    TurnContextPayload,
    TurnMode,
    TurnPhase,
    TurnRecordPayload,
    parse,
    serialize,
)

ID = "abc123XYZ"


def offer(**changes: object) -> AttachmentOfferPayload:
    fields: dict[str, object] = {
        "ref": "r1",
        "name": "notes.md",
        "bytes": 12,
        "mime": "text/markdown",
    }
    return AttachmentOfferPayload.model_validate(fields | changes)


def test_an_offer_round_trips_through_the_wire() -> None:
    message = AttachmentOffer(payload=offer())

    parsed = parse(serialize(message))

    assert parsed == message
    assert parsed.type is MessageType.ATTACHMENT_OFFER


def test_an_offer_declares_its_size_so_it_can_be_refused_before_any_bytes_move() -> None:
    """The lesson of `speech/body_limit.py`: a limit applied after the buffer
    has already spent what it was protecting."""
    assert "bytes" in AttachmentOfferPayload.model_fields
    assert offer(bytes=25_000_000).bytes == 25_000_000


def test_an_offer_without_a_size_is_refused() -> None:
    with pytest.raises(ValidationError):
        AttachmentOfferPayload.model_validate({"ref": "r1", "name": "notes.md"})


def test_an_offer_of_a_negative_size_is_refused() -> None:
    with pytest.raises(ValidationError):
        offer(bytes=-1)


def test_an_offer_needs_no_type() -> None:
    """A file of a kind nothing can name is still a file."""
    assert offer(mime=None).mime is None


def test_an_offer_with_a_mime_that_could_break_a_header_is_refused() -> None:
    """The type is reported back and may reach a `Content-Type`; a newline in
    it is a header injection, not a media type."""
    with pytest.raises(ValidationError):
        offer(mime="text/plain\r\nX-Evil: 1")


@pytest.mark.parametrize("name", ["", "a" * 256])
def test_an_unusable_name_is_refused(name: str) -> None:
    with pytest.raises(ValidationError):
        offer(name=name)


def test_a_name_the_store_will_have_to_sanitise_is_still_accepted_here() -> None:
    """Validation is not the sanitiser. The protocol takes what the user
    called the file; the store decides what to call it on disk, and a name
    refused here would be a file the user simply cannot send."""
    assert offer(name="../../etc/passwd").name == "../../etc/passwd"
    assert offer(name="рапорт-финал.pdf").name == "рапорт-финал.pdf"


def test_the_bridge_issues_the_id_and_the_chunk_size() -> None:
    payload = AttachmentAcceptedPayload(ref="r1", id=ID, chunk_bytes=262_144)

    parsed = parse(serialize(AttachmentAccepted(payload=payload)))

    assert parsed.payload == payload


def test_an_accepted_message_with_no_chunk_size_is_refused() -> None:
    """A client that guessed the chunk size could be refused frame by frame."""
    with pytest.raises(ValidationError):
        AttachmentAcceptedPayload.model_validate({"ref": "r1", "id": ID})


def test_a_stored_message_names_the_file_as_it_was_stored() -> None:
    """The chip shows this, not the client's own name: the two differ whenever
    the store had to sanitise one."""
    payload = AttachmentStoredPayload(id=ID, name="passwd", bytes=12)

    parsed = parse(serialize(AttachmentStored(payload=payload)))

    assert parsed.payload == payload


def test_a_turn_carries_attachments_as_ids_not_paths() -> None:
    """The client's whole say in which file this is. There is no
    client-supplied path on this route, so there is nothing to traverse."""
    context = TurnContextPayload(attachments=[ID])

    assert context.attachments == [ID]
    assert "path" not in str(TurnContextPayload.model_fields["attachments"])


def test_a_turn_with_no_attachments_is_unchanged() -> None:
    """An optional field an older client never sends must read as absent."""
    assert TurnContextPayload().attachments == []


def test_a_turn_begin_with_attachments_round_trips() -> None:
    message = TurnBegin(
        turn="t-1",
        payload=TurnBeginPayload(
            mode=TurnMode.TEXT,
            text="what is in this?",
            context=TurnContextPayload(files=["/srv/notes/a.md"], attachments=[ID]),
        ),
    )

    assert parse(serialize(message)) == message


def test_more_attachments_than_a_turn_allows_are_refused() -> None:
    with pytest.raises(ValidationError):
        TurnContextPayload(attachments=[f"id{n:06d}" for n in range(MAX_TURN_ATTACHMENTS + 1)])


def test_an_attachment_id_that_is_not_one_the_bridge_issues_is_refused() -> None:
    with pytest.raises(ValidationError):
        TurnContextPayload(attachments=["../../etc/passwd"])


def test_a_turn_record_names_the_attachments_for_a_page_that_was_not_there() -> None:
    """`context.attachments` are ids. A page that connects mid-turn, or after
    a reload, has never seen an `attachment.stored` and could only draw an id
    on the chip, so the record says what each one is called."""
    record = TurnRecordPayload(
        turn="t-1",
        phase=TurnPhase.AGENT_RUNNING,
        label="Working",
        context=TurnContextPayload(attachments=[ID]),
        attachments=[AttachmentInfo(id=ID, name="notes.md", bytes=12)],
    )

    assert record.attachments[0].name == "notes.md"
    assert [info.id for info in record.attachments] == record.context.attachments


def test_a_turn_record_without_attachments_is_unchanged() -> None:
    record = TurnRecordPayload(turn="t-1", phase=TurnPhase.IDLE, label="Ready")

    assert record.attachments == []


def test_the_version_moved_because_a_client_now_sends_something_new() -> None:
    """A v10 bridge would ignore `context.attachments` and answer as if the
    user had attached nothing, which is a silent wrong answer. Refusing to
    connect is the better failure."""
    from onprem_jarvis.protocol import PROTOCOL_VERSION

    # Attachments arrived in v11 and stay; the exact version is pinned once,
    # in tests/unit/protocol/test_messages.py.
    assert PROTOCOL_VERSION >= 11

    body = '{"ref": "r1", "name": "a", "bytes": 1}'
    with pytest.raises(ProtocolVersionError):
        parse(f'{{"v": 10, "type": "attachment.offer", "payload": {body}}}')


def test_an_unknown_message_type_is_still_refused() -> None:
    with pytest.raises(ProtocolError):
        parse('{"v": 12, "type": "attachment.enormous", "payload": {}}')
