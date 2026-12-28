"""Tests for one browser connection: hello, dispatch, joining and leaving the audience."""

from __future__ import annotations

import asyncio
import json
import logging
import struct
from collections.abc import AsyncIterator, Sequence
from typing import Any

import pytest

from onprem_jarvis.bridge.channel import BrowserChannel
from onprem_jarvis.bridge.client_log import ClientLogRelay
from onprem_jarvis.bridge.exceptions import BrowserDisconnectedError
from onprem_jarvis.bridge.last_reply import LastReply
from onprem_jarvis.bridge.redaction import Redactor
from onprem_jarvis.bridge.session import BrowserSession
from onprem_jarvis.bridge.session_liveness import SessionLiveness
from onprem_jarvis.bridge.skills import SkillCatalog
from onprem_jarvis.bridge.turn_audience import TurnAudience
from onprem_jarvis.bridge.turn_record import TurnRecorder
from onprem_jarvis.protocol import (
    PROTOCOL_VERSION,
    AttachmentHeader,
    AudioHeader,
    CapabilitiesPayload,
    ErrorCode,
    FilesSyncPayload,
    ReplyDelta,
    ReplyDeltaPayload,
    TurnBegin,
    TurnContextPayload,
    TurnPhase,
    encode_attachment_frame,
    encode_audio_frame,
)

from .fake_turn_deps import FakeSkillSource, RecordingSink


class FakeSocket:
    def __init__(self, frames: Sequence[str | bytes]) -> None:
        self._frames = list(frames)

    def __aiter__(self) -> AsyncIterator[str | bytes]:
        return self._iterate()

    async def _iterate(self) -> AsyncIterator[str | bytes]:
        for frame in self._frames:
            yield frame


class FakeTurns:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    async def begin(self, message: TurnBegin) -> None:
        self.calls.append(("begin", message.turn))

    async def receive_audio(self, header: AudioHeader, payload: bytes) -> None:
        self.calls.append(("audio", (header.seq, payload)))

    async def abort(self, turn: str | None) -> None:
        self.calls.append(("abort", turn))

    async def new_session(self) -> None:
        self.calls.append(("new_session", None))

    async def drop_recording(self, turn: str) -> None:
        self.calls.append(("drop_recording", turn))


def frame(type_: str, payload: dict[str, Any], **envelope: Any) -> str:
    return json.dumps({"v": 12, "type": type_, "payload": payload, **envelope})


def watchers() -> TurnAudience:
    return TurnAudience(Redactor(), TurnRecorder(), LastReply())


class RecordingUploads:
    """`AttachmentUploads`, recording what the session routed to it."""

    def __init__(self) -> None:
        self.offers: list[Any] = []
        self.chunks: list[tuple[Any, bytes]] = []

    async def offer(self, message: Any) -> None:
        self.offers.append(message)

    async def receive(self, header: Any, payload: bytes) -> None:
        self.chunks.append((header, payload))


def run_session(
    frames: Sequence[str | bytes],
    *,
    ready: bool = True,
    skills: SkillCatalog | None = None,
    audience: TurnAudience | None = None,
    replies: LastReply | None = None,
    files: Any = None,
    vault_root: str | None = None,
    capabilities: CapabilitiesPayload | None = None,
    uploads: RecordingUploads | None = None,
) -> tuple[FakeTurns, list[Any]]:
    sink = RecordingSink()
    turns = FakeTurns()

    async def is_ready() -> bool:
        return ready

    channel = BrowserChannel(sink, Redactor())
    session = BrowserSession(
        FakeSocket(frames),
        turns,
        channel,
        sink=sink,
        audience=audience or watchers(),
        replies=replies or LastReply(),
        liveness=SessionLiveness(channel, is_ready),
        client_log=ClientLogRelay(),
        skills=skills,
        files=files,
        vault_root=vault_root,
        capabilities=capabilities,
        uploads=uploads,
    )
    asyncio.run(session.run())
    sent = [json.loads(f) for f in sink.frames if isinstance(f, str)]
    return turns, sent


def test_hello_is_acknowledged_with_readiness() -> None:
    _, sent = run_session([frame("hello", {"v": PROTOCOL_VERSION})], ready=False)

    assert sent == [{"v": 12, "type": "hello.ack", "payload": {"ready": False}}]


def test_hello_ack_names_the_vault_root_for_the_obsidian_plug_in() -> None:
    _, sent = run_session([hello()], vault_root="/data/vault")

    assert sent[0]["payload"] == {"ready": True, "vault_root": "/data/vault"}


def test_hello_ack_tells_the_page_what_the_agent_can_do() -> None:
    """The page hides the Skills and Files tabs a backend does not declare."""
    _, sent = run_session([hello()], capabilities=CapabilitiesPayload(skills=True, files=False))

    assert sent[0]["payload"]["capabilities"] == {
        "skills": True,
        "files": False,
        "attachments": False,
    }


def test_hello_with_other_version_is_rejected() -> None:
    """A hand-written client whose envelope and payload disagree about the version."""
    _, sent = run_session([frame("hello", {"v": 2})])

    assert sent[0]["type"] == "error"
    assert sent[0]["payload"]["code"] == "version"


def test_a_stale_page_is_told_to_reload_rather_than_called_malformed() -> None:
    """A real stale page stamps one version into both envelope and payload.

    The old test above sent a mismatched pair no page can produce (`wire.js`
    stamps both from one constant), so it passed while the branch it covers was
    unreachable: a genuinely stale page failed envelope validation first and was
    rejected as a generic `protocol` error with no instruction in it.
    """
    stale = json.dumps({"v": 8, "type": "hello", "payload": {"v": 8}})

    _, sent = run_session([stale])

    assert sent[0]["type"] == "error"
    assert sent[0]["payload"]["code"] == "version"
    assert "Reload the page" in sent[0]["payload"]["message"]


def test_a_rejected_frame_logs_why_it_was_rejected(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The code alone cannot be diagnosed: the reason is what names the field."""
    stale = json.dumps({"v": 8, "type": "hello", "payload": {"v": 8}})

    with caplog.at_level(logging.WARNING):
        run_session([stale])

    rejected = [r for r in caplog.records if r.msg == "bridge.session.frame.rejected"]
    assert rejected, "the rejection was not logged"
    assert getattr(rejected[0], "peer_version", None) == 8
    assert "v8" in getattr(rejected[0], "reason", "")


def test_frames_are_dispatched_to_the_turn_controller() -> None:
    audio = encode_audio_frame(AudioHeader(turn="t-1", seq=0, final=True, mime="audio/webm"), b"A")

    turns, _ = run_session(
        [
            frame("turn.begin", {"mode": "voice"}, turn="t-1"),
            audio,
            frame("turn.abort", {}, turn="t-1"),
        ]
    )

    assert turns.calls == [
        ("begin", "t-1"),
        ("audio", (0, b"A")),
        ("abort", "t-1"),
        ("drop_recording", "t-1"),
    ]


@pytest.mark.parametrize(
    "bad",
    ["not json", frame("reply.final", {"text": "x"}), b"\x00\x00\x00\xffjunk"],
)
def test_bad_or_unexpected_frames_get_a_protocol_error(bad: str | bytes) -> None:
    turns, sent = run_session([bad])

    assert sent[0]["type"] == "error"
    assert sent[0]["payload"]["code"] == "protocol"
    assert turns.calls == []


def test_disconnect_leaves_any_turn_running(logs: pytest.LogCaptureFixture) -> None:
    """Leaving the screen must not stop the agent's work."""
    turns, _ = run_session([frame("turn.begin", {"mode": "text", "text": "hi"}, turn="t-1")])

    assert turns.calls == [("begin", "t-1")]
    assert "bridge.session.closed" in logs.messages


def test_client_log_is_logged_and_never_answered(logs: pytest.LogCaptureFixture) -> None:
    payload = {"event": "player.playback.failed", "level": "error", "fields": {"error": "X"}}

    turns, sent = run_session([frame("client.log", payload, turn="t-1")])

    assert sent == []
    assert turns.calls == []
    assert "bridge.client.player.playback.failed" in logs.messages


def test_a_client_log_is_stamped_with_the_client_that_said_hello(
    logs: pytest.LogCaptureFixture,
) -> None:
    """The identity arrives once, in `hello`, and marks every later line."""
    identity = {"v": PROTOCOL_VERSION, "client": "obsidian", "client_version": "0.0.20"}
    payload = {"event": "mic.recording.stopped", "level": "info", "fields": {"bytes": 0}}

    run_session([frame("hello", identity), frame("client.log", payload, turn="t-1")])

    [record] = [r for r in logs.records if r.msg == "bridge.client.mic.recording.stopped"]
    assert record.__dict__["client"] == "obsidian"
    assert record.__dict__["client_version"] == "0.0.20"


def test_hello_records_which_client_connected(logs: pytest.LogCaptureFixture) -> None:
    """A connection that logs no events at all must still be identifiable."""
    identity = {"v": PROTOCOL_VERSION, "client": "web", "os": "ios/26"}

    run_session([frame("hello", identity)])

    [record] = [r for r in logs.records if r.msg == "bridge.session.hello"]
    assert (record.__dict__["client"], record.__dict__["client_os"]) == ("web", "ios/26")


class LingeringSocket:
    """Yields its frames, then stays open for `linger_s` before closing."""

    def __init__(self, frames: Sequence[str | bytes], linger_s: float) -> None:
        self._frames = list(frames)
        self._linger_s = linger_s

    def __aiter__(self) -> AsyncIterator[str | bytes]:
        return self._iterate()

    async def _iterate(self) -> AsyncIterator[str | bytes]:
        for frame in self._frames:
            yield frame
        await asyncio.sleep(self._linger_s)


def run_lingering(
    answers: list[bool], linger_s: float, *, heartbeat_s: float = 60.0, sink: Any = None
) -> tuple[list[Any], list[bool]]:
    sink = sink or RecordingSink()
    remaining = list(answers)
    asked: list[bool] = []

    async def is_ready() -> bool:
        answer = remaining.pop(0) if len(remaining) > 1 else remaining[0]
        asked.append(answer)
        return answer

    channel = BrowserChannel(sink, Redactor())
    session = BrowserSession(
        LingeringSocket([frame("hello", {"v": PROTOCOL_VERSION})], linger_s),
        FakeTurns(),
        channel,
        sink=sink,
        audience=watchers(),
        replies=LastReply(),
        liveness=SessionLiveness(channel, is_ready, recheck_s=0.01, heartbeat_s=heartbeat_s),
        client_log=ClientLogRelay(),
    )
    asyncio.run(session.run())
    return [json.loads(f) for f in sink.frames if isinstance(f, str)], asked


def test_not_ready_at_hello_is_rechecked_and_announced_once_ready(
    logs: pytest.LogCaptureFixture,
) -> None:
    sent, _ = run_lingering([False, False, True], linger_s=0.3)

    readiness = [m["payload"]["ready"] for m in sent if m["type"] == "hello.ack"]
    assert readiness == [False, True]
    assert "bridge.session.ready.recovered" in logs.messages


def test_ready_at_hello_is_not_rechecked() -> None:
    _, asked = run_lingering([True], linger_s=0.1)

    assert asked == [True]


def test_recheck_stops_when_the_browser_leaves() -> None:
    sent, asked = run_lingering([False], linger_s=0.05)

    assert [m["payload"]["ready"] for m in sent if m["type"] == "hello.ack"] == [False]
    assert len(asked) < 50


def test_session_new_is_routed_to_the_turn_controller() -> None:
    turns, _ = run_session([frame("session.new", {})])

    assert turns.calls == [("new_session", None)]


def test_skills_list_is_answered_with_the_skills() -> None:
    skills = SkillCatalog(FakeSkillSource("weather"))

    _, sent = run_session([frame("skills.list", {})], skills=skills)

    assert sent == [
        {
            "v": PROTOCOL_VERSION,
            "type": "skills",
            "payload": {"skills": [{"name": "weather", "description": "About weather."}]},
        }
    ]


def test_skills_list_without_a_catalog_is_refused() -> None:
    _, sent = run_session([frame("skills.list", {})])

    assert [m["payload"]["code"] for m in sent] == ["protocol"]


class FakeFollower:
    """Records `files.sync` requests and whether it was closed."""

    def __init__(self) -> None:
        self.synced: list[FilesSyncPayload] = []
        self.closed = False

    async def sync(self, request: FilesSyncPayload) -> None:
        self.synced.append(request)

    def close(self) -> None:
        self.closed = True


def test_files_sync_goes_to_the_follower_which_closes_with_the_session() -> None:
    follower = FakeFollower()

    run_session([frame("files.sync", {"root": "/a"})], files=follower)

    assert [request.root for request in follower.synced] == ["/a"]
    assert follower.closed


def test_files_sync_without_a_files_tab_is_refused() -> None:
    _, sent = run_session([frame("files.sync", {"root": "/a"})])

    assert [m["payload"]["code"] for m in sent] == ["protocol"]


def test_after_hello_the_bridge_sends_heartbeats_until_the_browser_leaves() -> None:
    """A page that hears nothing for a while knows its connection is dead."""
    sent, _ = run_lingering([True], linger_s=0.25, heartbeat_s=0.05)

    types = [m["type"] for m in sent]
    assert types[0] == "hello.ack"
    assert 2 <= types.count("heartbeat") <= 6
    assert sent[1] == {"v": PROTOCOL_VERSION, "type": "heartbeat", "payload": {}}


def test_no_heartbeat_before_hello() -> None:
    _, sent = run_session([frame("session.new", {})])

    assert [m for m in sent if m["type"] == "heartbeat"] == []


class ClosingSink:
    """Accepts the hello.ack, then fails as a dropped connection does."""

    def __init__(self) -> None:
        self.frames: list[str | bytes] = []

    async def send(self, frame: str | bytes) -> None:
        if self.frames:
            raise BrowserDisconnectedError("gone")
        self.frames.append(frame)


def test_a_heartbeat_into_a_dropped_connection_stops_quietly() -> None:
    sent, _ = run_lingering([True], linger_s=0.15, heartbeat_s=0.02, sink=ClosingSink())

    assert [m["type"] for m in sent] == ["hello.ack"]


def hello() -> str:
    return frame("hello", {"v": PROTOCOL_VERSION})


def test_hello_ack_carries_the_latest_turn_for_a_page_that_comes_back() -> None:
    audience = watchers()

    async def a_turn_while_away() -> None:
        await audience.turn_began(
            "t-1",
            session="s-1",
            phase=TurnPhase.AGENT_RUNNING,
            label="Thinking…",
            context=TurnContextPayload(),
            heard="what time is it",
        )
        await audience.send(ReplyDelta(turn="t-1", payload=ReplyDeltaPayload(text="It is")))

    asyncio.run(a_turn_while_away())

    _, sent = run_session([hello()], audience=audience)

    [ack] = sent
    assert ack["payload"]["ready"] is True
    assert ack["payload"]["turn"]["turn"] == "t-1"
    assert ack["payload"]["turn"]["heard"] == "what time is it"
    assert ack["payload"]["turn"]["reply"] == "It is"


def test_a_page_that_said_hello_hears_the_turns_until_it_leaves() -> None:
    audience = watchers()
    sink = RecordingSink()
    heard: list[int] = []

    class Socket:
        def __aiter__(self) -> AsyncIterator[str | bytes]:
            return self._iterate()

        async def _iterate(self) -> AsyncIterator[str | bytes]:
            yield hello()
            heard.append(audience.watching)
            await audience.send(ReplyDelta(turn="t-1", payload=ReplyDeltaPayload(text="Hi")))

    async def is_ready() -> bool:
        return True

    channel = BrowserChannel(sink, Redactor())
    session = BrowserSession(
        Socket(),
        FakeTurns(),
        channel,
        sink=sink,
        audience=audience,
        replies=LastReply(),
        liveness=SessionLiveness(channel, is_ready),
        client_log=ClientLogRelay(),
    )
    asyncio.run(session.run())

    types = [json.loads(f)["type"] for f in sink.frames if isinstance(f, str)]
    assert heard == [1]
    assert types == ["hello.ack", "reply.delta"]
    assert audience.watching == 0


def test_a_page_that_never_said_hello_never_joins() -> None:
    audience = watchers()

    run_session([frame("session.new", {})], audience=audience)

    assert audience.watching == 0


def test_a_second_hello_on_the_same_connection_is_answered_without_rejoining() -> None:
    _, sent = run_session([hello(), hello()])

    assert [m["type"] for m in sent] == ["hello.ack", "hello.ack"]


def test_leaving_mid_recording_drops_only_that_recording() -> None:
    turns, _ = run_session([frame("turn.begin", {"mode": "voice"}, turn="t-1")])

    assert turns.calls == [("begin", "t-1"), ("drop_recording", "t-1")]


def test_leaving_after_a_typed_turn_drops_nothing() -> None:
    turns, _ = run_session(
        [
            frame("turn.begin", {"mode": "voice"}, turn="t-1"),
            frame("turn.begin", {"mode": "text", "text": "hi"}, turn="t-2"),
        ]
    )

    assert turns.calls == [("begin", "t-1"), ("begin", "t-2")]


def test_replay_resends_the_kept_reply_to_the_page_that_asked() -> None:
    replies = LastReply()
    replies.begin("t-1")
    replies.caption("t-1", 0, "It is noon.")
    replies.keep("t-1", b"OggS1")

    _, sent = run_session([frame("reply.replay", {}, turn="t-1")], replies=replies)

    assert [m["type"] for m in sent] == ["reply.segment"]
    assert sent[0]["payload"] == {"segment": 0, "text": "It is noon."}


def test_replay_of_a_reply_no_longer_kept_says_so(logs: pytest.LogCaptureFixture) -> None:
    _, sent = run_session([frame("reply.replay", {}, turn="t-1")])

    [error] = sent
    assert error["turn"] == "t-1"
    assert error["payload"]["code"] == "replay_unavailable"
    assert "bridge.session.replay.unavailable" in logs.messages


def test_replay_without_a_turn_is_a_protocol_error() -> None:
    _, sent = run_session([frame("reply.replay", {})])

    assert [m["payload"]["code"] for m in sent] == ["protocol"]


ATTACHMENT = AttachmentHeader(id="abc123XYZ", seq=0, final=True)


def codes(sent: list[Any]) -> list[str]:
    """The error codes the page was sent, in order."""
    return [f["payload"]["code"] for f in sent if f["type"] == "error"]


def test_a_binary_attachment_frame_goes_to_the_uploads_not_the_turn() -> None:
    """One socket carries both kinds of binary frame, told apart by the
    header's `kind`. An attachment reaching `receive_audio` would be played."""
    uploads = RecordingUploads()

    turns, _ = run_session([encode_attachment_frame(ATTACHMENT, b"file bytes")], uploads=uploads)

    assert uploads.chunks == [(ATTACHMENT, b"file bytes")]
    assert turns.calls == []


def test_a_binary_audio_frame_still_goes_to_the_turn() -> None:
    uploads = RecordingUploads()
    header = AudioHeader(turn="t-1", seq=0, final=True)

    turns, _ = run_session([encode_audio_frame(header, b"audio")], uploads=uploads)

    assert turns.calls == [("audio", (0, b"audio"))]
    assert uploads.chunks == []


def test_an_attachment_frame_without_a_store_is_refused() -> None:
    """A bridge with no attachment root declares none, so a client that sends
    one anyway is told rather than quietly ignored."""
    _, sent = run_session([encode_attachment_frame(ATTACHMENT, b"x")])

    assert codes(sent) == [ErrorCode.PROTOCOL]


def test_an_offer_without_a_store_is_refused() -> None:
    _, sent = run_session([frame("attachment.offer", {"ref": "r1", "name": "a.md", "bytes": 1})])

    assert codes(sent) == [ErrorCode.PROTOCOL]


def test_an_offer_with_a_store_reaches_the_uploads() -> None:
    uploads = RecordingUploads()

    _, sent = run_session(
        [frame("attachment.offer", {"ref": "r1", "name": "a.md", "bytes": 1})], uploads=uploads
    )

    assert [message.payload.ref for message in uploads.offers] == ["r1"]
    assert codes(sent) == []


def test_a_binary_frame_of_an_unknown_kind_is_refused() -> None:
    """A future kind must not be read as audio and played."""
    frames = [struct.pack(">I", 16) + b'{"kind":"video"}' + b"x"]

    _, sent = run_session(frames, uploads=RecordingUploads())

    assert codes(sent) == [ErrorCode.PROTOCOL]
