"""Plays fixed turns through the real bridge, as the phone does, and times them.

Step 1 of `docs/plans/completed/plan-turn-latency-part-1.md` needs repeatable
turns without the phone. This is the client half: it speaks the browser
protocol, so the bridge cannot tell it from the web app, and it records when
each reply frame arrived. The bridge's own `bridge.turn.timeline` log is the
other half; `onprem_jarvis.latency.report` joins the two by turn id.

Times are milliseconds from `t0`: the send tap. For a text turn that is the
`turn.begin` frame. For a voice turn every chunk but the last is sent first,
as the phone streams while recording, and `t0` is the final chunk.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Final, Protocol

from onprem_jarvis.latency.exceptions import DriverError
from onprem_jarvis.protocol import (
    AudioHeader,
    Error,
    Hello,
    HelloAck,
    HelloPayload,
    ReplyDelta,
    ReplyFinal,
    Status,
    Transcript,
    TurnBegin,
    TurnBeginPayload,
    TurnMode,
    TurnPhase,
    decode_audio_frame,
    encode_audio_frame,
    parse,
    serialize,
)
from onprem_jarvis.protocol.messages import PROTOCOL_VERSION

#: The phone's recorder emits a chunk every 250 ms; ~4 KiB at its bitrate.
CHUNK_BYTES: Final = 4096
TURN_TIMEOUT_S: Final = 300.0


@dataclass(frozen=True)
class Prompt:
    """One fixed prompt, labelled by the reply length it asks for."""

    label: str
    text: str


#: Short, medium and long replies, so the report can see how stages scale.
PROMPTS: Final = (
    Prompt("short", "What is the capital of France? Answer in one short sentence."),
    Prompt("medium", "Why is the sky blue? Answer in about three sentences."),
    Prompt("long", "Explain how a refrigerator keeps food cold, in about six sentences."),
)


class Connection(Protocol):
    """A WebSocket to the bridge: text frames are JSON, binary frames audio."""

    async def send(self, frame: str | bytes) -> None:
        """Send one frame."""

    async def recv(self) -> str | bytes:
        """Wait for the next frame."""


@dataclass
class TurnResult:
    """What the client saw of one turn. `marks` are ms from the send tap."""

    turn: str
    mode: str
    prompt: str
    outcome: str = "ok"
    marks: dict[str, int] = field(default_factory=dict)
    reply_chars: int = 0
    audio_bytes: int = 0

    def to_json(self) -> str:
        """One JSON line for the results file."""
        return json.dumps(asdict(self), separators=(",", ":"))


async def open_session(connection: Connection) -> None:
    """Send `hello` and insist the bridge is ready for a turn.

    Raises:
        DriverError: The first frame was not a ready `hello.ack`.
    """
    await connection.send(serialize(Hello(payload=HelloPayload(v=PROTOCOL_VERSION))))
    reply = await connection.recv()
    message = parse(reply) if isinstance(reply, str) else None
    if not isinstance(message, HelloAck) or not message.payload.ready:
        raise DriverError(f"Bridge did not answer hello with a ready hello.ack: {reply!r:.200}")


async def run_turn(
    connection: Connection,
    *,
    turn: str,
    prompt: Prompt,
    clip: bytes | None = None,
    mime: str = "audio/ogg",
    clock: Callable[[], float] = time.monotonic,
    timeout_s: float = TURN_TIMEOUT_S,
) -> TurnResult:
    """Play one turn and time every reply frame until the bridge is idle again.

    Args:
        connection: An open session (see `open_session`).
        turn: A fresh turn id.
        prompt: What to ask; its text is sent for a text turn.
        clip: The recorded question. Present means a voice turn.
        mime: The clip's container.
        clock: Monotonic seconds.
        timeout_s: Longest wait for the turn to finish.

    Raises:
        TimeoutError: The bridge never went idle for this turn.
    """
    mode = TurnMode.VOICE if clip is not None else TurnMode.TEXT
    result = TurnResult(turn, str(mode), prompt.label)
    text = None if clip is not None else prompt.text
    await connection.send(
        serialize(TurnBegin(turn=turn, payload=TurnBeginPayload(mode=mode, text=text)))
    )
    if clip is not None:
        chunks = [clip[i : i + CHUNK_BYTES] for i in range(0, len(clip), CHUNK_BYTES)] or [b""]
        for seq, chunk in enumerate(chunks[:-1]):
            await connection.send(_audio(turn, seq, chunk, final=False, mime=mime))
        t0 = clock()
        await connection.send(_audio(turn, len(chunks) - 1, chunks[-1], final=True, mime=mime))
    else:
        t0 = clock()
    async with asyncio.timeout(timeout_s):
        while not await _receive(connection, result, lambda: round((clock() - t0) * 1000)):
            pass
    return result


def _audio(turn: str, seq: int, chunk: bytes, *, final: bool, mime: str) -> bytes:
    return encode_audio_frame(AudioHeader(turn=turn, seq=seq, final=final, mime=mime), chunk)


async def _receive(connection: Connection, result: TurnResult, now: Callable[[], int]) -> bool:
    """Record one frame; True once the bridge reports this turn idle."""
    frame = await connection.recv()
    marks = result.marks
    if isinstance(frame, bytes):
        header, payload = decode_audio_frame(frame)
        if header.turn == result.turn:
            marks.setdefault("first_audio", now())
            result.audio_bytes += len(payload)
            if header.final:
                marks["last_audio"] = now()
        return False
    message = parse(frame)
    if message.turn != result.turn:
        return False
    if isinstance(message, Transcript):
        marks.setdefault("transcript", now())
    elif isinstance(message, ReplyDelta):
        marks.setdefault("first_delta", now())
    elif isinstance(message, ReplyFinal):
        marks["reply_final"] = now()
        result.reply_chars = len(message.payload.text)
    elif isinstance(message, Error):
        result.outcome = message.payload.code
    elif isinstance(message, Status) and message.payload.phase is TurnPhase.IDLE:
        marks["idle"] = now()
        return True
    return False
