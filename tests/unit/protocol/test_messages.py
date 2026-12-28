"""Behavior of the control-frame contract.

The protocol is the one thing three modules share, so these tests are the
contract: every type round-trips, and every malformed frame is rejected with a
message that names the problem.
"""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from onprem_jarvis.core.exceptions import ProtocolError, ProtocolVersionError
from onprem_jarvis.protocol import (
    MAX_TURN_FILES,
    MAX_TURN_SKILLS,
    MAX_TURN_TEXT,
    PROTOCOL_VERSION,
    CapabilitiesPayload,
    Error,
    ErrorPayload,
    FilesDelta,
    FilesDeltaPayload,
    FilesSnapshot,
    FilesSnapshotPayload,
    FilesSync,
    FilesSyncPayload,
    Heartbeat,
    Hello,
    HelloAck,
    HelloAckPayload,
    HelloPayload,
    Message,
    MessageType,
    PatchOp,
    ReplyDelta,
    ReplyDeltaPayload,
    ReplyFinal,
    ReplyFinalPayload,
    ReplyReplay,
    ReplySegment,
    ReplySegmentPayload,
    SessionNew,
    SkillInfo,
    Skills,
    SkillsList,
    SkillsPayload,
    Status,
    StatusPayload,
    Transcript,
    TranscriptPayload,
    TurnAbort,
    TurnBegin,
    TurnBeginPayload,
    TurnContextPayload,
    TurnMode,
    TurnPhase,
    TurnRecordPayload,
    parse,
    serialize,
)

EVERY_MESSAGE: list[Message] = [
    Hello(payload=HelloPayload(v=PROTOCOL_VERSION)),
    HelloAck(payload=HelloAckPayload(ready=True)),
    HelloAck(
        payload=HelloAckPayload(
            ready=True,
            turn=TurnRecordPayload(
                turn="t-1",
                phase=TurnPhase.AGENT_RUNNING,
                label="Thinking…",
                heard="what time is it",
                context=TurnContextPayload(skills=["weather"]),
                reply="It is",
            ),
        )
    ),
    TurnBegin(turn="t-1", payload=TurnBeginPayload(mode=TurnMode.VOICE)),
    TurnBegin(turn="t-1", payload=TurnBeginPayload(mode=TurnMode.TEXT, text="hello")),
    TurnAbort(turn="t-1"),
    ReplyReplay(turn="t-1"),
    Transcript(turn="t-1", payload=TranscriptPayload(text="turn on the lights")),
    ReplyDelta(turn="t-1", seq=0, payload=ReplyDeltaPayload(text="Sure")),
    ReplyFinal(turn="t-1", payload=ReplyFinalPayload(text="Sure, done.")),
    ReplySegment(turn="t-1", payload=ReplySegmentPayload(segment=0, text="Sure, done.")),
    SessionNew(),
    SkillsList(),
    Heartbeat(),
    FilesSync(payload=FilesSyncPayload(root="/r", epoch="e", version=3)),
    FilesSnapshot(
        payload=FilesSnapshotPayload(
            root="/r", roots=["/r"], epoch="e", version=0, hash="h", entries={"a": "dir"}
        )
    ),
    FilesDelta(
        payload=FilesDeltaPayload(
            root="/r",
            epoch="e",
            base=0,
            version=1,
            hash="h",
            patch=[
                PatchOp(op="add", path="/a~1b.md", value="file"),
                PatchOp(op="remove", path="/c"),
            ],
        )
    ),
    Skills(payload=SkillsPayload(skills=[SkillInfo(name="weather", description="Forecasts.")])),
    Status(turn="t-1", payload=StatusPayload(phase=TurnPhase.AGENT_RUNNING, label="thinking")),
    Error(payload=ErrorPayload(code="stt_failed", message="no audio decoded", retryable=True)),
]


@pytest.mark.parametrize("message", EVERY_MESSAGE, ids=lambda m: str(m.type))
def test_every_message_type_round_trips(message: Message) -> None:
    """Serialize then parse must return an identical message."""
    assert parse(serialize(message)) == message


@pytest.mark.parametrize("message", EVERY_MESSAGE, ids=lambda m: str(m.type))
def test_round_trip_accepts_bytes_as_well_as_text(message: Message) -> None:
    """WebSocket libraries hand over bytes or str; both must work."""
    assert parse(serialize(message).encode("utf-8")) == message


def test_serialize_omits_unset_envelope_fields() -> None:
    """A relay-era envelope should not carry nulls for fields nobody set."""
    frame = serialize(Hello(payload=HelloPayload(v=PROTOCOL_VERSION)))
    assert '"turn"' not in frame
    assert '"seq"' not in frame


def test_messages_are_immutable() -> None:
    """A forwarded message must not be mutable in place by a later handler."""
    message = Transcript(turn="t-1", payload=TranscriptPayload(text="hi"))
    with pytest.raises(ValidationError):
        message.payload.text = "tampered"


def test_parse_rejects_a_future_protocol_version() -> None:
    """A newer peer must be refused loudly, not half-understood."""
    with pytest.raises(ProtocolError) as caught:
        parse(f'{{"v": {PROTOCOL_VERSION + 1}, "type": "hello", "payload": {{"v": 1}}}}')
    assert f"v{PROTOCOL_VERSION}" in str(caught.value)


def test_parse_names_the_peers_version_when_it_is_not_ours() -> None:
    """A stale page is a version mismatch, and must be told apart from a bad frame.

    The envelope pins `v`, so a mismatch fails validation before any handler
    sees it. Without a distinct error the only signal is a generic rejection,
    which is what left a cached v8 page retrying for 36 minutes on 2026-10-19.
    """
    with pytest.raises(ProtocolVersionError) as caught:
        parse('{"v": 8, "type": "hello", "payload": {"v": 8}}')
    assert caught.value.peer_version == 8
    assert f"v{PROTOCOL_VERSION}" in str(caught.value)


def test_parse_rejects_a_bad_frame_as_a_plain_protocol_error() -> None:
    """Only a version mismatch is a version mismatch: a typo must not look like one."""
    with pytest.raises(ProtocolError) as caught:
        parse(f'{{"v": {PROTOCOL_VERSION}, "type": "hello", "payload": {{}}}}')
    assert not isinstance(caught.value, ProtocolVersionError)


def test_parse_rejects_a_frame_that_is_not_json() -> None:
    """Pydantic reports malformed JSON as a validation problem, not a ValueError."""
    with pytest.raises(ProtocolError) as caught:
        parse("{nope")
    assert not isinstance(caught.value, ProtocolVersionError)
    assert "JSON" in str(caught.value)


def test_parse_rejects_a_frame_that_is_not_an_object() -> None:
    """A list declares no version, so it is malformed rather than mismatched."""
    with pytest.raises(ProtocolError) as caught:
        parse("[]")
    assert not isinstance(caught.value, ProtocolVersionError)


def test_parse_treats_a_non_numeric_version_as_malformed() -> None:
    """`"v": true` is a broken frame, not a peer speaking version 1.

    `bool` is an `int` in Python, so without the guard a frame declaring
    `true` would be read as version 1 and reported as a mismatch.
    """
    with pytest.raises(ProtocolError) as caught:
        parse('{"v": true, "type": "hello", "payload": {"v": 1}}')
    assert not isinstance(caught.value, ProtocolVersionError)


def test_parse_rejects_an_unknown_message_type() -> None:
    """Unknown types mean a version mismatch, so fail rather than ignore."""
    with pytest.raises(ProtocolError):
        parse('{"v": 12, "type": "turn.teleport", "payload": {}}')


def test_parse_rejects_a_missing_type() -> None:
    """`type` is the discriminator; without it nothing can be validated."""
    with pytest.raises(ProtocolError):
        parse('{"v": 12, "payload": {}}')


def test_parse_rejects_a_payload_that_does_not_match_its_type() -> None:
    """A transcript without text is a bug worth surfacing immediately."""
    with pytest.raises(ProtocolError):
        parse('{"v": 12, "type": "transcript", "payload": {"wrong": 1}}')


def test_parse_rejects_unknown_payload_fields() -> None:
    """Silently dropping an unexpected field hides protocol drift."""
    with pytest.raises(ProtocolError):
        parse('{"v": 12, "type": "transcript", "payload": {"text": "hi", "extra": 1}}')


def test_parse_rejects_a_negative_sequence_number() -> None:
    """Receivers order by seq, so a negative value is meaningless."""
    with pytest.raises(ProtocolError):
        parse('{"v": 12, "type": "reply.delta", "seq": -1, "payload": {"text": "x"}}')


def test_parse_rejects_non_json() -> None:
    """Garbage on the wire must produce a clear framing error."""
    with pytest.raises(ProtocolError) as caught:
        parse("not json at all")
    assert "JSON" in str(caught.value) or "frame" in str(caught.value)


def test_error_payload_defaults_to_not_retryable() -> None:
    """Offering a retry on an unrecoverable failure is worse than not offering."""
    assert ErrorPayload(code="x", message="y").retryable is False


def test_turn_abort_payload_is_optional_on_the_wire() -> None:
    """An abort carries no data, so the sender should not have to send any."""
    message = parse('{"v": 12, "type": "turn.abort", "turn": "t-1"}')
    assert message.type is MessageType.TURN_ABORT


def test_protocol_is_v12_since_a_client_now_says_which_client_it_is() -> None:
    """The version is pinned so a bump is a deliberate edit, never a drift.

    v12 added `hello`'s identity (`client`, `client_version`, `host`, `os`)
    and raised `client.log`'s field cap from 8 to 12. The cap is what forces
    the bump: a client that truncates to 12 against a bridge allowing 8 would
    lose its fullest frames (`onprem_jarvis.protocol.messages`).
    """
    assert PROTOCOL_VERSION == 12


def test_heartbeat_needs_no_payload() -> None:
    assert parse('{"v": 12, "type": "heartbeat"}').type is MessageType.HEARTBEAT


def test_turn_context_carries_absolute_file_paths() -> None:
    payload = json.dumps({"mode": "voice", "context": {"files": ["/data/repos/a.md"]}})
    message = parse(f'{{"v": 12, "type": "turn.begin", "turn": "t", "payload": {payload}}}')
    assert isinstance(message, TurnBegin)
    assert message.payload.context.files == ["/data/repos/a.md"]


@pytest.mark.parametrize(
    "files", [["relative/a.md"], ["/"], [f"/f{i}" for i in range(MAX_TURN_FILES + 1)]]
)
def test_turn_context_rejects_relative_or_too_many_paths(files: list[str]) -> None:
    payload = json.dumps({"mode": "voice", "context": {"files": files}})
    with pytest.raises(ProtocolError):
        parse(f'{{"v": 12, "type": "turn.begin", "turn": "t", "payload": {payload}}}')


def test_files_sync_needs_nothing() -> None:
    message = parse('{"v": 12, "type": "files.sync"}')
    assert isinstance(message, FilesSync)
    assert message.payload.root is None


def test_patch_ops_are_limited_to_what_a_flat_tree_needs() -> None:
    bad = '{"root": "/r", "epoch": "e", "base": 0, "version": 1, "hash": "h", '
    bad += '"patch": [{"op": "copy", "path": "/a", "from": "/b"}]}'
    with pytest.raises(ProtocolError):
        parse(f'{{"v": 12, "type": "files.delta", "payload": {bad}}}')


def test_turn_begin_without_context_has_none() -> None:
    message = parse('{"v": 12, "type": "turn.begin", "turn": "t", "payload": {"mode": "voice"}}')
    assert isinstance(message, TurnBegin)
    assert message.payload.context.skills == []


def test_turn_begin_carries_the_trays_skills() -> None:
    raw = '{"mode": "text", "text": "hi", "context": {"skills": ["weather", "gh-issues"]}}'
    message = parse(f'{{"v": 12, "type": "turn.begin", "turn": "t", "payload": {raw}}}')
    assert isinstance(message, TurnBegin)
    assert message.payload.context.skills == ["weather", "gh-issues"]


@pytest.mark.parametrize(
    "skills",
    [
        [f"s{i}" for i in range(MAX_TURN_SKILLS + 1)],  # OpenClaw's limit
        ["two words"],
        ["$weather"],
        [""],
    ],
)
def test_turn_context_rejects_what_openclaw_could_not_resolve(skills: list[str]) -> None:
    payload = json.dumps({"mode": "voice", "context": {"skills": skills}})
    with pytest.raises(ProtocolError):
        parse(f'{{"v": 12, "type": "turn.begin", "turn": "t", "payload": {payload}}}')


def test_turn_begin_accepts_text_up_to_the_cap() -> None:
    payload = json.dumps({"mode": "text", "text": "a" * MAX_TURN_TEXT})
    message = parse(f'{{"v": 12, "type": "turn.begin", "turn": "t", "payload": {payload}}}')
    assert isinstance(message, TurnBegin)
    assert message.payload.text == "a" * MAX_TURN_TEXT


def test_turn_begin_rejects_text_over_the_cap() -> None:
    """Unbounded text would forward a whole 16 MiB frame to the agent."""
    payload = json.dumps({"mode": "text", "text": "a" * (MAX_TURN_TEXT + 1)})
    with pytest.raises(ProtocolError):
        parse(f'{{"v": 12, "type": "turn.begin", "turn": "t", "payload": {payload}}}')


def test_session_new_needs_no_payload() -> None:
    """End session carries no data: the bridge picks the new conversation."""
    message = parse('{"v": 12, "type": "session.new"}')
    assert message.type is MessageType.SESSION_NEW


def test_reply_segment_needs_a_non_negative_segment() -> None:
    with pytest.raises(ProtocolError):
        parse('{"v": 12, "type": "reply.segment", "payload": {"segment": -1, "text": "x"}}')


def test_a_move_carries_its_from_pointer_on_the_wire() -> None:
    op = {"op": "move", "path": "/b.md", "from": "/a.md"}
    body = {"root": "/r", "epoch": "e", "base": 0, "version": 1, "hash": "h", "patch": [op]}
    message = parse(json.dumps({"v": 12, "type": "files.delta", "payload": body}))

    assert isinstance(message, FilesDelta)
    assert message.payload.patch[0].from_ == "/a.md"
    assert json.loads(serialize(message))["payload"]["patch"] == [op]


def test_hello_ack_without_a_turn_leaves_it_out() -> None:
    """A page with nothing to catch up on sees the v8 shape plus nothing."""
    frame = json.loads(serialize(HelloAck(payload=HelloAckPayload(ready=True))))
    assert frame["payload"] == {"ready": True}


def test_a_turn_record_starts_with_nothing_heard_or_replied() -> None:
    record = TurnRecordPayload(turn="t-1", phase=TurnPhase.RECEIVING_AUDIO, label="Listening…")
    assert (record.heard, record.reply, record.answered, record.error) == (None, None, False, None)


def test_reply_replay_needs_no_payload() -> None:
    message = parse('{"v": 12, "type": "reply.replay", "turn": "t-1"}')
    assert (message.type, message.turn) == (MessageType.REPLY_REPLAY, "t-1")


def test_a_turn_record_counts_the_sentences_spoken() -> None:
    record = TurnRecordPayload(turn="t-1", phase=TurnPhase.IDLE, label="Ready", spoken=3)
    assert record.spoken == 3
    assert TurnRecordPayload(turn="t-1", phase=TurnPhase.IDLE, label="Ready").spoken == 0


def test_hello_ack_without_capabilities_leaves_them_out() -> None:
    """An optional field, so a bridge that declares nothing says nothing."""
    frame = json.loads(serialize(HelloAck(payload=HelloAckPayload(ready=True))))
    assert "capabilities" not in frame["payload"]


def test_hello_ack_carries_what_the_agent_can_do() -> None:
    payload = HelloAckPayload(ready=True, capabilities=CapabilitiesPayload(skills=True))
    frame = json.loads(serialize(HelloAck(payload=payload)))
    assert frame["payload"]["capabilities"] == {
        "skills": True,
        "files": False,
        "attachments": False,
    }


def test_capabilities_default_to_promising_nothing() -> None:
    offered = CapabilitiesPayload()

    assert (offered.skills, offered.files, offered.attachments) == (False, False, False)
