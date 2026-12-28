"""Behavior of the binary attachment frame codec.

An attachment's bytes travel as binary frames, framed exactly as audio is
(`onprem_jarvis.protocol.framing`). The two must never be confused for each
other, which is what most of these tests are about.
"""

from __future__ import annotations

import struct

import pytest
from pydantic import ValidationError

from onprem_jarvis.core.exceptions import ProtocolError
from onprem_jarvis.protocol import (
    MAX_HEADER_BYTES,
    AttachmentHeader,
    AudioHeader,
    decode_attachment_frame,
    decode_audio_frame,
    encode_attachment_frame,
    encode_audio_frame,
    peek_kind,
)


def test_frame_round_trips_header_and_payload() -> None:
    """The payload must survive untouched; a file is opaque to the protocol."""
    header = AttachmentHeader(id="abc123XY", seq=3, final=True)
    payload = b"\x00\x01\x02binary\xff"

    decoded_header, decoded_payload = decode_attachment_frame(
        encode_attachment_frame(header, payload)
    )

    assert decoded_header == header
    assert decoded_payload == payload


def test_a_header_says_it_is_an_attachment_on_the_wire() -> None:
    """`kind` is what tells a receiver which decoder to use, so it is sent."""
    frame = encode_attachment_frame(AttachmentHeader(id="abc123XY", seq=0), b"x")

    assert b'"kind":"attachment"' in frame


def test_an_audio_header_does_not_say_its_kind() -> None:
    """Audio frames keep the bytes they had before attachments existed.

    `kind` defaults to `audio` and is excluded as a default, so a bridge that
    has never heard of attachments sees exactly what it always saw. This is
    what makes the binary frame backwards-compatible in one direction.
    """
    frame = encode_audio_frame(AudioHeader(turn="t-1", seq=0), b"x")

    assert b"kind" not in frame
    assert peek_kind(frame) == "audio"


def test_peek_kind_reads_an_attachment_without_validating_the_rest() -> None:
    frame = encode_attachment_frame(AttachmentHeader(id="abc123XY", seq=0), b"x")

    assert peek_kind(frame) == "attachment"


def test_peek_kind_on_an_unknown_kind_reports_it_rather_than_guessing() -> None:
    """A future kind must not be read as audio, which would mis-play it."""
    frame = struct.pack(">I", 16) + b'{"kind":"video"}' + b"x"

    assert peek_kind(frame) == "video"


def test_an_audio_frame_is_refused_by_the_attachment_decoder() -> None:
    frame = encode_audio_frame(AudioHeader(turn="t-1", seq=0), b"x")

    with pytest.raises(ProtocolError, match="validation"):
        decode_attachment_frame(frame)


def test_an_attachment_frame_is_refused_by_the_audio_decoder() -> None:
    """`AudioHeader` forbids extra fields, so this fails loudly, not silently."""
    frame = encode_attachment_frame(AttachmentHeader(id="abc123XY", seq=0), b"x")

    with pytest.raises(ProtocolError, match="validation"):
        decode_audio_frame(frame)


def test_a_truncated_frame_says_so() -> None:
    frame = encode_attachment_frame(AttachmentHeader(id="abc123XY", seq=0), b"payload")

    with pytest.raises(ProtocolError, match="truncated"):
        decode_attachment_frame(frame[:6])


def test_a_frame_too_short_for_a_length_prefix_says_so() -> None:
    with pytest.raises(ProtocolError, match="too short"):
        decode_attachment_frame(b"\x00\x00")


def test_an_implausible_header_length_is_a_framing_error() -> None:
    """A corrupt prefix must not make the receiver allocate on its word."""
    with pytest.raises(ProtocolError, match="length prefix"):
        decode_attachment_frame(struct.pack(">I", MAX_HEADER_BYTES + 1) + b"{}")


def test_a_header_that_is_not_json_says_so() -> None:
    with pytest.raises(ProtocolError, match="validation"):
        decode_attachment_frame(struct.pack(">I", 3) + b"not" + b"x")


def test_peek_kind_on_a_header_that_is_not_json_says_so() -> None:
    with pytest.raises(ProtocolError, match="JSON"):
        peek_kind(struct.pack(">I", 3) + b"not")


def test_peek_kind_on_a_header_that_is_not_an_object_says_so() -> None:
    with pytest.raises(ProtocolError, match="kind"):
        peek_kind(struct.pack(">I", 2) + b"[]")


@pytest.mark.parametrize("bad", ["", "short", "has space", "has/slash", "a" * 65, "dots.ok?"])
def test_an_id_that_is_not_one_the_bridge_issues_is_refused(bad: str) -> None:
    """The id is the whole of the client's say in which file this is.

    It is opaque and bridge-issued, so anything that is not shaped like one
    is a bug or an attack, never a file name to be helpful about.
    """
    with pytest.raises(ValidationError):
        AttachmentHeader(id=bad, seq=0)


def test_a_negative_sequence_number_is_refused() -> None:
    with pytest.raises(ValidationError):
        AttachmentHeader(id="abc123XY", seq=-1)


def test_a_header_carries_no_file_name_or_type() -> None:
    """The name and the type are in the offer, not on every chunk.

    The binary frames then carry no user content at all, so a relay can
    forward them and a log can name them without going near what the file is.
    """
    assert set(AttachmentHeader.model_fields) == {"kind", "id", "seq", "final"}


def test_an_extra_field_is_refused() -> None:
    with pytest.raises(ValidationError):
        AttachmentHeader.model_validate({"id": "abc123XY", "seq": 0, "name": "secret.pdf"})


def test_an_over_long_header_is_refused_rather_than_sent() -> None:
    """Nothing in the header can grow, but the guard is shared with audio."""
    header = AttachmentHeader(id="a" * 64, seq=0)
    with pytest.raises(ProtocolError, match="over the"):
        encode_attachment_frame(header, b"x", max_header_bytes=4)


def test_a_final_frame_may_carry_no_payload() -> None:
    """An upload of nothing is still an upload; the store decides what to do."""
    header, payload = decode_attachment_frame(
        encode_attachment_frame(AttachmentHeader(id="abc123XY", seq=0, final=True), b"")
    )

    assert (header.final, payload) == (True, b"")
