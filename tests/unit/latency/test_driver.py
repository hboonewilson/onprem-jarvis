"""The turn driver: speaks the browser protocol and times each reply frame."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable

import pytest

from onprem_jarvis.latency.driver import (
    CHUNK_BYTES,
    Connection,
    DriverError,
    Prompt,
    TurnResult,
    open_session,
    run_turn,
)
from onprem_jarvis.protocol import (
    AudioHeader,
    Error,
    ErrorPayload,
    HelloAck,
    HelloAckPayload,
    ReplyDelta,
    ReplyDeltaPayload,
    ReplyFinal,
    ReplyFinalPayload,
    Status,
    StatusPayload,
    Transcript,
    TranscriptPayload,
    TurnBegin,
    TurnPhase,
    decode_audio_frame,
    encode_audio_frame,
    parse,
    serialize,
)

PROMPT = Prompt("short", "What is the capital of France?")


class Scripted:
    """Answers with fixed frames; each frame read moves the clock 100 ms."""

    def __init__(self, frames: Iterable[str | bytes]) -> None:
        self.frames = list(frames)
        self.sent: list[str | bytes] = []
        self.now = 0.0

    async def send(self, frame: str | bytes) -> None:
        self.sent.append(frame)

    async def recv(self) -> str | bytes:
        if not self.frames:
            await asyncio.sleep(10)
        self.now += 0.1
        return self.frames.pop(0)

    def clock(self) -> float:
        return self.now


def status(phase: TurnPhase, turn: str = "t-1") -> str:
    return serialize(Status(turn=turn, payload=StatusPayload(phase=phase, label="x")))


def audio(seq: int, final: bool, data: bytes = b"OggS", turn: str = "t-1") -> bytes:
    return encode_audio_frame(AudioHeader(turn=turn, seq=seq, final=final), data)


REPLY = [
    status(TurnPhase.AGENT_RUNNING),
    serialize(ReplyDelta(turn="t-1", payload=ReplyDeltaPayload(text="Paris "))),
    serialize(ReplyFinal(turn="t-1", payload=ReplyFinalPayload(text="Paris is."))),
    audio(0, final=False),
    audio(1, final=True, data=b"xx"),
    status(TurnPhase.IDLE),
]


def play(connection: Scripted, *, clip: bytes | None = None, timeout_s: float = 5.0) -> TurnResult:
    conn: Connection = connection
    turn = run_turn(
        conn, turn="t-1", prompt=PROMPT, clip=clip, clock=connection.clock, timeout_s=timeout_s
    )
    return asyncio.run(turn)


def test_text_turn_times_each_reply_frame_from_the_send() -> None:
    connection = Scripted(REPLY)

    result = play(connection)

    [begin] = connection.sent
    assert isinstance(begin, str)
    message = parse(begin)
    assert isinstance(message, TurnBegin)
    assert message.payload.text == PROMPT.text
    assert result.marks == {
        "first_delta": 200,
        "reply_final": 300,
        "first_audio": 400,
        "last_audio": 500,
        "idle": 600,
    }
    assert (result.mode, result.outcome, result.reply_chars, result.audio_bytes) == (
        "text",
        "ok",
        9,
        6,
    )


def test_voice_turn_streams_chunks_and_starts_the_clock_at_the_final_one() -> None:
    transcript = serialize(Transcript(turn="t-1", payload=TranscriptPayload(text="capital?")))
    connection = Scripted([transcript, *REPLY])
    clip = b"a" * (CHUNK_BYTES * 2 + 1)

    result = play(connection, clip=clip)

    headers = [decode_audio_frame(f)[0] for f in connection.sent if isinstance(f, bytes)]
    assert [(h.seq, h.final, h.mime) for h in headers] == [
        (0, False, "audio/ogg"),
        (1, False, "audio/ogg"),
        (2, True, "audio/ogg"),
    ]
    assert result.mode == "voice"
    assert result.marks["transcript"] == 100


def test_other_turns_frames_are_ignored() -> None:
    stray = [
        status(TurnPhase.IDLE, turn="t-0"),
        audio(0, final=True, turn="t-0"),
    ]
    connection = Scripted([*stray, *REPLY])

    result = play(connection)

    assert result.audio_bytes == 6
    assert result.marks["idle"] == 800


def test_an_error_frame_becomes_the_outcome() -> None:
    error = serialize(
        Error(turn="t-1", payload=ErrorPayload(code="agent_failed", message="x", retryable=True))
    )
    connection = Scripted([error, status(TurnPhase.IDLE)])

    result = play(connection)

    assert result.outcome == "agent_failed"


def test_a_turn_that_never_idles_times_out() -> None:
    connection = Scripted([status(TurnPhase.AGENT_RUNNING)])

    with pytest.raises(TimeoutError):
        play(connection, timeout_s=0.05)


def test_result_serializes_as_one_json_line() -> None:
    line = TurnResult("t-1", "text", "short", marks={"idle": 5}).to_json()

    assert "\n" not in line
    assert '"marks":{"idle":5}' in line


def test_session_needs_a_ready_hello_ack() -> None:
    ready = Scripted([serialize(HelloAck(payload=HelloAckPayload(ready=True)))])
    asyncio.run(open_session(ready))
    assert '"hello"' in str(ready.sent[0])

    for reply in (serialize(HelloAck(payload=HelloAckPayload(ready=False))), b"\x00"):
        with pytest.raises(DriverError):
            asyncio.run(open_session(Scripted([reply])))
