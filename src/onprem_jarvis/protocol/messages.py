"""The browser <-> bridge wire contract: JSON control frames.

One envelope shape carries every control message, discriminated by `type`:

```python
{"v": 10, "type": "transcript", "turn": "t-1", "seq": 0, "payload": {...}}
```

Audio travels as binary frames instead — see `onprem_jarvis.protocol.audio`.

This module and `onprem_jarvis.protocol.codec` (the union, `parse` and `serialize`)
are the single source of truth for the contract. Neither has I/O or knowledge
of WebSockets, so both sides can import them and a future relay can forward
frames it does not understand.

**Adding a message type means bumping `PROTOCOL_VERSION`** (and the envelope's
`v` literal with it). That friction is intentional. v2 added `client.log`.
v3 added reply segments to audio headers (`onprem_jarvis.protocol.audio`): a change
to how the browser plays a reply, so an older page must refuse, not mis-play.
v4 added `reply.segment`, each segment's text for live captions. v5 added
`session.new`: End session starts a fresh agent conversation. v6 added the
context tray: `skills.list`, `skills`, and `turn.begin`'s `context`. v7 added
the Files tab: `files.sync`, `files.snapshot`, `files.delta`, and
`context.files`. v8 added `heartbeat`, so a page notices a dead connection in
seconds rather than minutes. v9 added `hello.ack`'s `turn`: a turn now runs on
whether or not a page is connected, and a page that comes back catches up
from the latest turn's record. v10 added `reply.replay` and the record's
`spoken`: the bridge keeps the latest reply's audio for a page to play again.

**Narrowing what an existing field accepts is not a bump.** This stayed v10
when the 2026-11-04 security review capped `turn.begin`'s `text`
(`MAX_TURN_TEXT`) and constrained an audio header's `mime` to a media type:
the message set, the field meanings and what a conforming client sends are
unchanged, so the only frames newly refused are ones no client produces.
Bumping would make every deployed page and plug-in refuse to connect
(`web/core/wire.js`) over inputs that never occur. A change to what a peer
*sends*, or to how it must *read* a frame, still bumps.

**Adding an optional field to an existing payload is not a bump either.** An
older peer ignores it; a newer one reads it as absent and keeps what it
already assumed. `hello.ack` gained `vault_root` that way, and then
`capabilities`, so a client can hide the Skills and Files affordances a
backend does not declare without a new message type.

v11 added attachments: `attachment.offer`, `attachment.accepted`,
`attachment.stored`, `attachment.refused`, a second kind of binary frame
(`onprem_jarvis.protocol.attachments`), and `turn.begin`'s
`context.attachments`. The new message types alone would be a bump; the field
is the reason it could not have been avoided. A v10 bridge would ignore
`context.attachments` and answer as though the user had attached nothing,
which is a silent wrong answer. A refused connection is the better failure.

v12 added the client's identity to `hello` (`client`, `client_version`,
`host`, `os`) and raised `client.log`'s field cap from 8 to 12. Both are
additive and optional, so by the rule above neither forces a bump on its own.
The cap is the reason it is one: the browser truncates to the cap it knows
(`MAX_FIELDS` in `web/core/diagnostics.js`), so a client built against 12
talking to a bridge that allows 8 would have its fullest frames refused —
`web.mic.recording.stopped` first, the one event worth having. A refused
connection beats a client whose best diagnostics vanish. The identity rides
along on the same bump; it is deliberately **not** a field on every event,
because that would spend a slot on the event that has none to spare
(`HelloPayload`).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from onprem_jarvis.protocol.files import (
    FilesDeltaPayload,
    FilesSnapshotPayload,
    FilesSyncPayload,
)
from onprem_jarvis.protocol.payloads import (
    AttachmentAcceptedPayload,
    AttachmentOfferPayload,
    AttachmentRefusedPayload,
    AttachmentStoredPayload,
    ClientLogPayload,
    ErrorPayload,
    HeartbeatPayload,
    HelloAckPayload,
    HelloPayload,
    ReplyDeltaPayload,
    ReplyFinalPayload,
    ReplyReplayPayload,
    ReplySegmentPayload,
    SessionNewPayload,
    SkillsListPayload,
    SkillsPayload,
    StatusPayload,
    TranscriptPayload,
    TurnAbortPayload,
    TurnBeginPayload,
)

PROTOCOL_VERSION = 12


class MessageType(StrEnum):
    """Every control message type. Binary audio frames are not listed here."""

    HELLO = "hello"
    HELLO_ACK = "hello.ack"
    TURN_BEGIN = "turn.begin"
    TURN_ABORT = "turn.abort"
    REPLY_REPLAY = "reply.replay"
    TRANSCRIPT = "transcript"
    REPLY_DELTA = "reply.delta"
    REPLY_FINAL = "reply.final"
    REPLY_SEGMENT = "reply.segment"
    STATUS = "status"
    ERROR = "error"
    CLIENT_LOG = "client.log"
    SESSION_NEW = "session.new"
    SKILLS_LIST = "skills.list"
    SKILLS = "skills"
    FILES_SYNC = "files.sync"
    FILES_SNAPSHOT = "files.snapshot"
    FILES_DELTA = "files.delta"
    HEARTBEAT = "heartbeat"
    ATTACHMENT_OFFER = "attachment.offer"
    ATTACHMENT_ACCEPTED = "attachment.accepted"
    ATTACHMENT_STORED = "attachment.stored"
    ATTACHMENT_REFUSED = "attachment.refused"


class _Envelope(BaseModel):
    """Common envelope fields."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    v: Literal[12] = 12
    turn: str | None = None
    seq: int | None = Field(default=None, ge=0)


class Hello(_Envelope):
    """Envelope for `hello`."""

    type: Literal[MessageType.HELLO] = MessageType.HELLO
    payload: HelloPayload


class HelloAck(_Envelope):
    """Envelope for `hello.ack`."""

    type: Literal[MessageType.HELLO_ACK] = MessageType.HELLO_ACK
    payload: HelloAckPayload


class TurnBegin(_Envelope):
    """Envelope for `turn.begin`."""

    type: Literal[MessageType.TURN_BEGIN] = MessageType.TURN_BEGIN
    payload: TurnBeginPayload


class TurnAbort(_Envelope):
    """Envelope for `turn.abort`."""

    type: Literal[MessageType.TURN_ABORT] = MessageType.TURN_ABORT
    payload: TurnAbortPayload = TurnAbortPayload()


class ReplyReplay(_Envelope):
    """Envelope for `reply.replay`."""

    type: Literal[MessageType.REPLY_REPLAY] = MessageType.REPLY_REPLAY
    payload: ReplyReplayPayload = ReplyReplayPayload()


class SessionNew(_Envelope):
    """Envelope for `session.new`, browser to bridge only."""

    type: Literal[MessageType.SESSION_NEW] = MessageType.SESSION_NEW
    payload: SessionNewPayload = SessionNewPayload()


class SkillsList(_Envelope):
    """Envelope for `skills.list`, browser to bridge only."""

    type: Literal[MessageType.SKILLS_LIST] = MessageType.SKILLS_LIST
    payload: SkillsListPayload = SkillsListPayload()


class Skills(_Envelope):
    """Envelope for `skills`, the answer to `skills.list`."""

    type: Literal[MessageType.SKILLS] = MessageType.SKILLS
    payload: SkillsPayload


class FilesSync(_Envelope):
    """Envelope for `files.sync`, browser to bridge only."""

    type: Literal[MessageType.FILES_SYNC] = MessageType.FILES_SYNC
    payload: FilesSyncPayload = FilesSyncPayload()


class FilesSnapshot(_Envelope):
    """Envelope for `files.snapshot`."""

    type: Literal[MessageType.FILES_SNAPSHOT] = MessageType.FILES_SNAPSHOT
    payload: FilesSnapshotPayload


class FilesDelta(_Envelope):
    """Envelope for `files.delta`."""

    type: Literal[MessageType.FILES_DELTA] = MessageType.FILES_DELTA
    payload: FilesDeltaPayload


class AttachmentOffer(_Envelope):
    """Envelope for `attachment.offer`, browser to bridge only."""

    type: Literal[MessageType.ATTACHMENT_OFFER] = MessageType.ATTACHMENT_OFFER
    payload: AttachmentOfferPayload


class AttachmentAccepted(_Envelope):
    """Envelope for `attachment.accepted`, bridge to browser only."""

    type: Literal[MessageType.ATTACHMENT_ACCEPTED] = MessageType.ATTACHMENT_ACCEPTED
    payload: AttachmentAcceptedPayload


class AttachmentStored(_Envelope):
    """Envelope for `attachment.stored`, bridge to browser only."""

    type: Literal[MessageType.ATTACHMENT_STORED] = MessageType.ATTACHMENT_STORED
    payload: AttachmentStoredPayload


class AttachmentRefused(_Envelope):
    """Envelope for `attachment.refused`, bridge to browser only."""

    type: Literal[MessageType.ATTACHMENT_REFUSED] = MessageType.ATTACHMENT_REFUSED
    payload: AttachmentRefusedPayload


class Heartbeat(_Envelope):
    """Envelope for `heartbeat`, bridge to browser only."""

    type: Literal[MessageType.HEARTBEAT] = MessageType.HEARTBEAT
    payload: HeartbeatPayload = HeartbeatPayload()


class Transcript(_Envelope):
    """Envelope for `transcript`."""

    type: Literal[MessageType.TRANSCRIPT] = MessageType.TRANSCRIPT
    payload: TranscriptPayload


class ReplyDelta(_Envelope):
    """Envelope for `reply.delta`."""

    type: Literal[MessageType.REPLY_DELTA] = MessageType.REPLY_DELTA
    payload: ReplyDeltaPayload


class ReplyFinal(_Envelope):
    """Envelope for `reply.final`."""

    type: Literal[MessageType.REPLY_FINAL] = MessageType.REPLY_FINAL
    payload: ReplyFinalPayload


class ReplySegment(_Envelope):
    """Envelope for `reply.segment`."""

    type: Literal[MessageType.REPLY_SEGMENT] = MessageType.REPLY_SEGMENT
    payload: ReplySegmentPayload


class Status(_Envelope):
    """Envelope for `status`."""

    type: Literal[MessageType.STATUS] = MessageType.STATUS
    payload: StatusPayload


class Error(_Envelope):
    """Envelope for `error`."""

    type: Literal[MessageType.ERROR] = MessageType.ERROR
    payload: ErrorPayload


class ClientLog(_Envelope):
    """Envelope for `client.log`, browser to bridge only."""

    type: Literal[MessageType.CLIENT_LOG] = MessageType.CLIENT_LOG
    payload: ClientLogPayload
