"""Payloads of the browser <-> bridge control frames, one class per message type.

Envelopes and parsing live in `messages`; this module is only the data each
message carries.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Final, TypeAlias

from pydantic import Field, StrictBool, StrictInt, StringConstraints

from onprem_jarvis.protocol.attachments import AttachmentId
from onprem_jarvis.protocol.audio import MediaType
from onprem_jarvis.protocol.base import Payload as _Payload

#: `noun.verb` to `noun.noun.noun.verb`, lower case: the house event style.
_CLIENT_EVENT: Final = r"^[a-z][a-z_]*(\.[a-z][a-z_]*){1,3}$"
#: Enough for an error name or a MIME type; too narrow for prose or markup.
_CLIENT_VALUE: Final = r"^[A-Za-z0-9_.;=/+: -]*$"

ClientLogValue: TypeAlias = (
    StrictBool | StrictInt | Annotated[str, StringConstraints(max_length=64, pattern=_CLIENT_VALUE)]
)
ClientLogKey: TypeAlias = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z_]{0,31}$")]


class TurnMode(StrEnum):
    """How the user started a turn."""

    VOICE = "voice"
    TEXT = "text"


class TurnPhase(StrEnum):
    """Coarse progress state shown while the agent works.

    Deliberately coarse in v0.1: one phase, no tool detail. The nested
    tool-call viewer will enrich `StatusPayload` without changing the message
    type.
    """

    IDLE = "idle"
    RECEIVING_AUDIO = "receiving_audio"
    TRANSCRIBING = "transcribing"
    AGENT_RUNNING = "agent_running"
    SYNTHESIZING = "synthesizing"


#: What a client calls itself: `web`, `obsidian`. A name, never a description.
ClientName: TypeAlias = Annotated[
    str, StringConstraints(min_length=1, max_length=24, pattern=r"^[a-z][a-z0-9_]*$")
]
#: A version, or a name and a version: `0.0.20`, `obsidian/1.15.1`, `ios/26`.
#: Narrow on purpose. A user agent string, a device name or a serial cannot
#: pass it, so the one field where PII would be tempting cannot carry any.
ClientTag: TypeAlias = Annotated[
    str, StringConstraints(min_length=1, max_length=32, pattern=r"^[a-z0-9][a-z0-9._/-]*$")
]


class HelloPayload(_Payload):
    """Client announces the protocol version it speaks, and which client it is.

    The identity travels **once per connection**, here, and not as a field on
    each event. Two reasons, both learned on 2026-11-29, when the bridge log
    could not tell the page from the plug-in:

    - A field on every event would spend one of `ClientLogPayload.fields`'
      slots, and `web.mic.recording.stopped` — the most diagnostic event in
      the system — has none to spare.
    - Sent once, the bridge stamps **every** `client.log` line of that
      connection, including every event that already exists, and can carry
      more than one field's worth: the client, its version, its host app and
      the platform.

    Every identity field is optional, so a client that says nothing but `v`
    still connects (`onprem_jarvis.latency` does).

    Attributes:
        v: The protocol version the client speaks. A mismatch is refused.
        client: Which client this is: `web`, `obsidian`.
        client_version: That client's own version, where it has one. The web
            page has none: the bridge serves it, so it is the bridge's.
        host: The host application and its version, `obsidian/1.15.1`; absent
            for the web page, which is its own host.
        os: The platform, coarse and best-effort: `ios/26`, `android/14`,
            `macos`. A major version at most, so it describes a platform and
            never a device.
    """

    v: int
    client: ClientName | None = None
    client_version: ClientTag | None = None
    host: ClientTag | None = None
    os: ClientTag | None = None


#: OpenClaw resolves at most eight skill references in one message.
MAX_TURN_SKILLS: Final = 8

#: A name OpenClaw's `$skill` references can match: letters, digits, `-`, `_`.
SkillName: TypeAlias = Annotated[
    str, StringConstraints(min_length=1, max_length=64, pattern=r"^[-A-Za-z0-9_]+$")
]


#: Files and folders one turn may carry; the agent reads or looks in each itself.
MAX_TURN_FILES: Final = 20

#: An absolute path, as the Files tab shows it.
FilePath: TypeAlias = Annotated[
    str, StringConstraints(min_length=2, max_length=4096, pattern=r"^/")
]


#: Uploads one turn may carry. Ten files is a message, not a backup.
MAX_TURN_ATTACHMENTS: Final = 10

#: A file name as a client offers it: what the user called the file. It is
#: never used as a path — the store sanitises it and answers with what it
#: chose — so anything a filesystem can hold is accepted here. A name that is
#: refused is a file the user simply cannot send.
AttachmentName: TypeAlias = Annotated[str, StringConstraints(min_length=1, max_length=255)]

#: A client's own token for an upload it has not been given an id for yet.
AttachmentRef: TypeAlias = Annotated[
    str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
]


class TurnContextPayload(_Payload):
    """What the user attached to one turn from the context tray.

    A reference and an attachment are not the same thing: `files` names a file
    the agent already has and reads live, and can write back to;
    `attachments` names a copy the bridge holds, which the agent reads and
    cannot write back through (docs/plans/completed/plan-attachments.md).

    Attributes:
        skills: Skill names, sent to the agent as `$name` references.
        files: Absolute paths under a Files root, listed for the agent: a
            file as it is, a folder with a trailing `/`.
        attachments: Ids of uploads the bridge holds, as **the bridge issued
            them**. A client never names a path here, so there is no path to
            traverse; the bridge resolves each id itself.
    """

    skills: list[SkillName] = Field(default_factory=list, max_length=MAX_TURN_SKILLS)
    files: list[FilePath] = Field(default_factory=list, max_length=MAX_TURN_FILES)
    attachments: list[AttachmentId] = Field(default_factory=list, max_length=MAX_TURN_ATTACHMENTS)


class AttachmentOfferPayload(_Payload):
    """Offer a file, before sending any of it.

    The bridge answers on the declared size alone, so a file over a limit
    costs nothing but this frame. The handlers' own running totals stay as the
    backstop for a client that understates it.

    Attributes:
        ref: The client's own token for this upload, echoed back in
            `attachment.accepted` so it can match the id to the file it picked.
        name: What the user calls the file.
        mime: What the client believes it is; omitted when nothing named it.
        bytes: How large the file is.
    """

    ref: AttachmentRef
    name: AttachmentName
    mime: MediaType | None = None
    bytes: int = Field(ge=0)


class AttachmentAcceptedPayload(_Payload):
    """The bridge will take that file, under this id.

    Attributes:
        ref: The client's token from the offer.
        id: The upload's id, which every binary frame for it carries. Issued
            here and never read from a client.
        chunk_bytes: The largest payload the bridge will take in one binary
            frame, so a client does not have to guess and be refused frame by
            frame.
    """

    ref: AttachmentRef
    id: AttachmentId
    chunk_bytes: int = Field(gt=0)


class AttachmentStoredPayload(_Payload):
    """That file is on disk and a turn may carry it.

    Attributes:
        id: The upload's id.
        name: What it is called now. This is what a chip shows: it differs
            from the offered name whenever the store had to sanitise one.
        bytes: How much was stored.
    """

    id: AttachmentId
    name: AttachmentName
    bytes: int = Field(ge=0)


class AttachmentRefusedPayload(_Payload):
    """That file will not be taken, and why.

    Carries the client's own `ref` rather than the bridge's id, so a client
    can mark the right chip whether the refusal came before it was given an
    id or part way through sending. It is not an `error` frame because an
    error is about the connection or the turn, and this is about one file: a
    client that could not tell which could only fail them all.

    Attributes:
        ref: The client's token from the offer.
        message: What to do about it, in words for the user.
    """

    ref: AttachmentRef
    message: str = Field(max_length=500)


class AttachmentInfo(_Payload):
    """One stored upload, named, for a page that never saw it arrive.

    Attributes:
        id: The upload's id, as `TurnContextPayload.attachments` holds it.
        name: What it is called.
        bytes: How large it is.
    """

    id: AttachmentId
    name: AttachmentName
    bytes: int = Field(ge=0)


#: Characters of typed text one turn may carry. A browser frame may be 16 MiB,
#: and `text` is forwarded to the agent as it is, so it is capped here rather
#: than left to the agent's own limits. Counted in characters, not bytes: a
#: paste that long is already far past anything a composer produces.
MAX_TURN_TEXT: Final = 32 * 1024

#: What the user typed, bounded: see `MAX_TURN_TEXT`.
TurnText: TypeAlias = Annotated[str, StringConstraints(max_length=MAX_TURN_TEXT)]


class TurnBeginPayload(_Payload):
    """Start a turn. `text` is set for text mode and omitted for voice."""

    mode: TurnMode
    text: TurnText | None = None
    context: TurnContextPayload = TurnContextPayload()


class TurnAbortPayload(_Payload):
    """Abandon the in-flight turn."""


class ReplyReplayPayload(_Payload):
    """Play the envelope's turn's spoken reply again: the bridge resends it."""


class SkillsListPayload(_Payload):
    """Ask for the agent's skills, for the context tray."""


class SkillInfo(_Payload):
    """One skill the user may attach to a turn.

    Attributes:
        name: The skill's name, also its `$name` reference.
        description: One line on what it does.
    """

    name: str
    description: str


class SkillsPayload(_Payload):
    """The skills the user may attach to a turn, by name."""

    skills: list[SkillInfo]


class HeartbeatPayload(_Payload):
    """The bridge is still there: sent every few seconds, so a page can tell a
    dead connection from a quiet one."""


class SessionNewPayload(_Payload):
    """Start a fresh agent conversation; the old one is kept on the gateway."""


class TranscriptPayload(_Payload):
    """What the user was heard to say."""

    text: str


class ReplyDeltaPayload(_Payload):
    """An incremental chunk of the agent's reply."""

    text: str


class ReplyFinalPayload(_Payload):
    """The agent's complete reply.

    This is the authoritative answer. It must be delivered even when speech
    synthesis fails.
    """

    text: str


class ReplySegmentPayload(_Payload):
    """What the next spoken segment of the reply says, sent just before its audio.

    Attributes:
        segment: The `segment` of the audio frames it captions, from zero.
        text: The segment's words, as shaped for speech.
    """

    segment: int = Field(ge=0)
    text: str


class StatusPayload(_Payload):
    """Coarse progress for the UI."""

    phase: TurnPhase
    label: str


class ErrorPayload(_Payload):
    """Something failed.

    `retryable` tells the UI whether to offer a retry rather than a dead end.
    """

    code: str
    message: str
    retryable: bool = False


class TurnRecordPayload(_Payload):
    """The bridge's account of the latest turn, for a page that (re)connects.

    The turn runs on the bridge whether or not a page is watching, so a page
    that left mid-turn catches up from this
    (docs/plans/completed/plan-persistent-turns.md). Text is as the page would
    have seen it: redacted.

    Attributes:
        turn: The turn's id.
        phase: Where it is now; `idle` once it has ended.
        label: The status label for `phase`.
        heard: What the user said or typed, once known.
        context: What the user attached from the context tray.
        reply: The reply text so far, or all of it once `answered`.
        answered: The final reply text is in.
        spoken: How many sentences of the reply were spoken; the bridge keeps
            the latest reply's audio, so a page can play it with `reply.replay`.
        attachments: What the turn's uploads are called. `context.attachments`
            holds their ids; a page that connects mid-turn or after a reload
            never saw an `attachment.stored` and could otherwise only draw an
            id on the chip.
        error: How the turn failed, if it did.
    """

    turn: str
    phase: TurnPhase
    label: str
    heard: str | None = None
    context: TurnContextPayload = Field(default_factory=TurnContextPayload)
    reply: str | None = None
    answered: bool = False
    spoken: int = Field(default=0, ge=0)
    attachments: list[AttachmentInfo] = Field(default_factory=list, max_length=MAX_TURN_ATTACHMENTS)
    error: ErrorPayload | None = None


class CapabilitiesPayload(_Payload):
    """What this bridge's agent offers beyond plain text turns.

    Mirrors `onprem_jarvis.bridge.agent.AgentCapabilities`, narrowed to what a client
    can see: a client hides the affordances for anything not declared here,
    rather than offering a tab that can never hold anything. All default to
    false, so a payload built without them promises nothing.

    `attachments` is not a backend capability on its own: an attachment
    reaches the agent as a path, so it needs both a store on the bridge
    (`BRIDGE_ATTACHMENT_ROOT`) and a backend that can open a path.
    """

    skills: bool = False
    files: bool = False
    attachments: bool = False


class HelloAckPayload(_Payload):
    """Bridge confirms the handshake and whether it can serve a turn.

    `turn` is the latest turn's record, if there is one: a page that comes
    back shows what happened while it was away. `vault_root` is the
    Obsidian vault's folder on the agent's machine (`BRIDGE_VAULT_ROOT`), so
    the plug-in can name a note by the path the agent reads. `capabilities`
    is what the agent behind this bridge can do; absent, a client keeps
    whatever it already assumed. `max_attachment_bytes` is this bridge's
    per-file limit, so a client can refuse a file by name before sending any
    of it rather than after.
    """

    ready: bool
    turn: TurnRecordPayload | None = None
    vault_root: FilePath | None = None
    capabilities: CapabilitiesPayload | None = None
    max_attachment_bytes: int | None = Field(default=None, gt=0)


class ClientLogLevel(StrEnum):
    """Severity of a browser diagnostic. The browser does not ship debug events."""

    INFO = "info"
    WARN = "warn"
    ERROR = "error"


#: Fields one `client.log` event may carry. `MAX_FIELDS` in
#: `web/core/diagnostics.js` mirrors it and a test asserts the two are equal:
#: the browser truncates to this number, so a client that gains a field
#: without a bump here would have its most useful frames refused. Raised from
#: 8 to 12 for v12, because `web.mic.recording.stopped` already filled eight
#: and the cap had become the limit on all further instrumentation.
MAX_CLIENT_LOG_FIELDS: Final = 12


class ClientLogPayload(_Payload):
    """A diagnostic event from the browser, for the bridge log.

    Bounded and content-free by construction: an event name, a level, and at
    most `MAX_CLIENT_LOG_FIELDS` short scalar fields such as an error name, a
    MIME type or a byte count. Never reply text, transcript text or error
    messages. Which client sent it is not a field here: it is in `hello`, and
    the bridge stamps it on (`onprem_jarvis.bridge.client_log`).
    """

    event: str = Field(max_length=64, pattern=_CLIENT_EVENT)
    level: ClientLogLevel
    fields: dict[ClientLogKey, ClientLogValue] = Field(
        default_factory=dict, max_length=MAX_CLIENT_LOG_FIELDS
    )
