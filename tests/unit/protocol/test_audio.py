"""Behavior of the binary audio frame codec."""

from __future__ import annotations

import struct

import pytest
from pydantic import ValidationError

from onprem_jarvis.core.exceptions import ProtocolError
from onprem_jarvis.protocol import (
    MAX_HEADER_BYTES,
    AudioHeader,
    decode_audio_frame,
    encode_audio_frame,
    peek_turn,
)


def test_frame_round_trips_header_and_payload() -> None:
    """The payload must survive untouched; audio is opaque to the protocol."""
    header = AudioHeader(turn="t-1", seq=3, final=True, mime="audio/mp4")
    payload = b"\x00\x01\x02binary\xff"
    decoded_header, decoded_payload = decode_audio_frame(encode_audio_frame(header, payload))
    assert decoded_header == header
    assert decoded_payload == payload


def test_frame_round_trips_an_empty_payload() -> None:
    """A final-only frame carries no audio and must still decode."""
    header = AudioHeader(turn="t-1", seq=9, final=True)
    decoded_header, payload = decode_audio_frame(encode_audio_frame(header, b""))
    assert decoded_header.final is True
    assert payload == b""


def test_mime_is_preserved_verbatim() -> None:
    """iOS reports mp4/AAC; assuming webm/opus would break the phone client."""
    header = AudioHeader(turn="t-1", seq=0, mime="audio/webm;codecs=opus")
    decoded, _ = decode_audio_frame(encode_audio_frame(header, b"x"))
    assert decoded.mime == "audio/webm;codecs=opus"


@pytest.mark.parametrize(
    "mime",
    ["audio/webm", "audio/webm;codecs=opus", "audio/mp4", "audio/x-m4a", "video/3gpp2"],
    ids=["plain", "parameters", "mp4", "x-type", "digits"],
)
def test_a_real_media_type_is_accepted(mime: str) -> None:
    assert AudioHeader(turn="t-1", seq=0, mime=mime).mime == mime


@pytest.mark.parametrize(
    "mime",
    [
        "audio/webm\r\nX-Injected: 1",
        "audio/webm; codecs=opus\r\n",
        "notamediatype",
        "audio/",
        "/webm",
        "audio/web m",
        "",
    ],
    ids=["crlf", "trailing-crlf", "no-slash", "no-subtype", "no-type", "space", "empty"],
)
def test_a_mime_that_is_not_a_media_type_is_rejected(mime: str) -> None:
    """`mime` reaches a multipart Content-Type: a header injection if unchecked."""
    with pytest.raises(ValidationError):
        AudioHeader(turn="t-1", seq=0, mime=mime)


def test_decode_rejects_a_frame_whose_mime_is_not_a_media_type() -> None:
    header = b'{"turn": "t-1", "seq": 0, "mime": "audio/webm\\r\\nX-Injected: 1"}'
    frame = struct.pack(">I", len(header)) + header + b"audio"
    with pytest.raises(ProtocolError):
        decode_audio_frame(frame)


def test_peek_turn_reads_the_turn_without_decoding_the_payload() -> None:
    """A relay routes on the turn id alone."""
    frame = encode_audio_frame(AudioHeader(turn="t-42", seq=0), b"lots of audio")
    assert peek_turn(frame) == "t-42"


def test_decode_rejects_a_frame_too_short_for_the_prefix() -> None:
    with pytest.raises(ProtocolError, match="too short"):
        decode_audio_frame(b"\x00\x01")


def test_decode_rejects_a_truncated_frame() -> None:
    """Truncation is a transport bug and must not look like a validation bug."""
    frame = encode_audio_frame(AudioHeader(turn="t-1", seq=0), b"audio")
    with pytest.raises(ProtocolError, match="truncated"):
        decode_audio_frame(frame[:6])


def test_decode_rejects_an_implausible_header_length() -> None:
    """A corrupt prefix must not make us trust a huge declared length."""
    with pytest.raises(ProtocolError, match="corrupt"):
        decode_audio_frame(struct.pack(">I", MAX_HEADER_BYTES + 1) + b"{}")


def test_decode_rejects_a_header_that_is_not_json() -> None:
    bad = b"not json"
    with pytest.raises(ProtocolError, match="JSON"):
        decode_audio_frame(struct.pack(">I", len(bad)) + bad)


def test_decode_rejects_a_header_missing_the_turn() -> None:
    bad = b'{"seq": 0}'
    with pytest.raises(ProtocolError, match="validation"):
        decode_audio_frame(struct.pack(">I", len(bad)) + bad)


def test_decode_rejects_a_negative_sequence_number() -> None:
    bad = b'{"turn": "t-1", "seq": -1}'
    with pytest.raises(ProtocolError, match="validation"):
        decode_audio_frame(struct.pack(">I", len(bad)) + bad)


def test_encode_rejects_an_oversized_header() -> None:
    """Headers carry routing only; anything large belongs in a control message."""
    with pytest.raises(ProtocolError, match="over the"):
        encode_audio_frame(AudioHeader(turn="t" * (MAX_HEADER_BYTES + 10), seq=0), b"")


@pytest.mark.parametrize(
    "frame",
    [b"", b"\x00", struct.pack(">I", 99) + b"{}"],
    ids=["empty", "one-byte", "corrupt-length"],
)
def test_peek_turn_rejects_unusable_frames(frame: bytes) -> None:
    with pytest.raises(ProtocolError):
        peek_turn(frame)


def test_peek_turn_rejects_a_header_without_a_turn() -> None:
    bad = b'{"seq": 0}'
    with pytest.raises(ProtocolError, match="turn"):
        peek_turn(struct.pack(">I", len(bad)) + bad)


def test_peek_turn_rejects_a_non_json_header() -> None:
    bad = b"nope"
    with pytest.raises(ProtocolError, match="JSON"):
        peek_turn(struct.pack(">I", len(bad)) + bad)


def test_a_reply_segment_header_round_trips() -> None:
    header = AudioHeader(turn="t-1", seq=4, segment=1, segment_final=True)
    decoded, _ = decode_audio_frame(encode_audio_frame(header, b"OggS"))
    assert decoded == header


def test_headers_without_a_segment_omit_the_segment_fields() -> None:
    frame = encode_audio_frame(AudioHeader(turn="t-1", seq=0, final=True), b"")
    assert b"segment" not in frame


def test_decode_rejects_a_negative_segment() -> None:
    header = b'{"turn": "t-1", "seq": 0, "segment": -1}'
    with pytest.raises(ProtocolError, match="segment"):
        decode_audio_frame(struct.pack(">I", len(header)) + header)


def test_segment_final_needs_a_segment() -> None:
    with pytest.raises(ValueError, match="segment"):
        AudioHeader(turn="t-1", seq=0, segment_final=True)
