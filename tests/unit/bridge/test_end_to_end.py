"""The slice's exit criteria, in-process: real bridge components, fake edges.

Gateway: the in-memory fake gateway. Speech: a stub HTTP server returning the
fixture Ogg. Browser: a recording sink. Everything between is the real code.
"""

from __future__ import annotations

import asyncio
import json
import struct
from typing import Any

import httpx

from onprem_jarvis.bridge.agent_echo import EchoAgent
from onprem_jarvis.bridge.agent_openai import OpenAIAgent
from onprem_jarvis.bridge.agent_openclaw import OpenClawAgent
from onprem_jarvis.bridge.brief import Briefing
from onprem_jarvis.bridge.channel import BrowserChannel
from onprem_jarvis.bridge.config_agents import OpenAISettings
from onprem_jarvis.bridge.gateway_client import GatewayClient
from onprem_jarvis.bridge.last_reply import LastReply
from onprem_jarvis.bridge.redaction import Redactor
from onprem_jarvis.bridge.speech_client import SpeechClient
from onprem_jarvis.bridge.speech_http import SpeechHttp
from onprem_jarvis.bridge.turn import TurnController
from onprem_jarvis.bridge.turn_audience import TurnAudience
from onprem_jarvis.bridge.turn_ports import TurnAgent
from onprem_jarvis.bridge.turn_record import TurnRecorder
from onprem_jarvis.bridge.turn_speech import replay_reply
from onprem_jarvis.bridge.turn_steps import TurnSteps
from onprem_jarvis.bridge.voice_sessions import VoiceSessions
from onprem_jarvis.protocol import (
    AudioHeader,
    TurnBegin,
    TurnBeginPayload,
    TurnMode,
    decode_audio_frame,
)

from .fake_gateway import FakeConnector, FakeGatewayTransport, chat_message
from .fake_turn_deps import RecordingSink

SESSION = "agent:main:voice"
TOKEN = "gw-token-0123456789"


class Bridge:
    """The real bridge's turn path with one watching page, around fake edges."""

    def __init__(
        self, reply_ogg: bytes, *, tts_status: int = 200, agent: TurnAgent | None = None
    ) -> None:
        self.gateway = FakeGatewayTransport()
        self.speech_requests: list[httpx.Request] = []

        def speech(request: httpx.Request) -> httpx.Response:
            self.speech_requests.append(request)
            if request.url.path.endswith("transcriptions"):
                return httpx.Response(200, json={"text": "what is the weather"})
            if tts_status != 200:
                return httpx.Response(tts_status, json={"error": "tts down"})
            # The segments route: one record (its text, then the fixture), then the end.
            text = b"Sunny and warm."
            body = struct.pack(">I", len(text)) + text + struct.pack(">I", len(reply_ogg))
            body += reply_ogg + struct.pack(">I", 0)
            return httpx.Response(200, content=body)

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(speech))
        self.sink = RecordingSink()
        agent = agent or OpenClawAgent(
            GatewayClient(FakeConnector(self.gateway), url="ws://gw", token=TOKEN, version="0.1.0")
        )
        speech_client = SpeechClient(
            SpeechHttp(self.http, client_name="bridge"),
            stt_url="http://s/v1/audio/transcriptions",
            tts_url="http://s/v1/audio/speech",
            voice="Aiden",
        )
        redactor = Redactor(literals=[TOKEN])
        self.last_reply = LastReply()
        self.audience = TurnAudience(redactor, TurnRecorder(), self.last_reply)
        sessions = VoiceSessions(SESSION, None)
        steps = TurnSteps(
            agent, speech_client, self.audience, redactor, sessions=sessions, briefing=Briefing()
        )
        self.turns = TurnController(steps, self.audience, sessions=sessions)

    async def watch(self) -> None:
        """The page says hello and joins the audience."""

        async def greet(record: object) -> None:
            return None

        await self.audience.join(self.sink, greet)

    def control(self) -> list[dict[str, Any]]:
        return [json.loads(f) for f in self.sink.frames if isinstance(f, str)]

    def types(self) -> list[str]:
        return [f["type"] for f in self.control()]

    def audio(self) -> bytes:
        frames = [decode_audio_frame(f) for f in self.sink.frames if isinstance(f, bytes)]
        return b"".join(payload for _, payload in sorted(frames, key=lambda f: f[0].seq))


def stream_reply(gateway: FakeGatewayTransport, *texts: str, tool_args: Any = None) -> None:
    """After chat.send: deltas for each cumulative text, a tool event, then final."""

    def on_request(method: str, params: dict[str, Any]) -> None:
        if method != "chat.send":
            return
        run_id, seq = params["idempotencyKey"], 0
        previous = ""
        for text in texts:
            seq += 2
            delta = {"seq": seq, "state": "delta", "deltaText": text[len(previous) :]}
            gateway.push_event("chat", {"runId": run_id, **delta, "message": chat_message(text)})
            previous = text
        if tool_args is not None:
            data = {"phase": "start", "name": "exec", "toolCallId": "t1", "args": tool_args}
            gateway.push_event(
                "agent", {"runId": run_id, "seq": seq + 1, "stream": "tool", "data": data}
            )
        final = {"seq": seq, "state": "final", "message": chat_message(previous)}
        gateway.push_event("chat", {"runId": run_id, **final})

    gateway.on_request = on_request


def text_turn(text: str = "what is the weather") -> TurnBegin:
    return TurnBegin(turn="t-1", payload=TurnBeginPayload(mode=TurnMode.TEXT, text=text))


def run_turn(bridge: Bridge, begin: TurnBegin) -> None:
    async def scenario() -> None:
        await bridge.watch()
        await bridge.turns.begin(begin)
        await bridge.turns.wait()
        await bridge.http.aclose()

    asyncio.run(scenario())


def test_full_text_turn_streams_reply_and_plays_fixture_audio(reply_ogg: bytes) -> None:
    bridge = Bridge(reply_ogg)
    stream_reply(bridge.gateway, "Sunny", "Sunny and warm.")

    run_turn(bridge, text_turn())

    deltas = [f["payload"]["text"] for f in bridge.control() if f["type"] == "reply.delta"]
    finals = [f["payload"]["text"] for f in bridge.control() if f["type"] == "reply.final"]
    # Deltas stop at the last complete word; the final carries the rest.
    assert "".join(deltas) == "Sunny and "
    assert finals == ["Sunny and warm."]
    assert bridge.audio() == reply_ogg
    assert json.loads(bridge.speech_requests[-1].read())["text"] == "Sunny and warm."
    assert "tool-events" in bridge.gateway.params("connect")["caps"]


def test_voice_turn_on_the_echo_agent_runs_end_to_end_with_no_gateway(reply_ogg: bytes) -> None:
    bridge = Bridge(reply_ogg, agent=EchoAgent(word_delay_s=0))

    async def scenario() -> None:
        await bridge.watch()
        await bridge.turns.begin(
            TurnBegin(turn="t-1", payload=TurnBeginPayload(mode=TurnMode.VOICE))
        )
        await bridge.turns.receive_audio(
            AudioHeader(turn="t-1", seq=0, final=True, mime="audio/mp4"), b"m4a-bytes"
        )
        await bridge.turns.wait()
        await bridge.http.aclose()

    asyncio.run(scenario())

    finals = [f["payload"]["text"] for f in bridge.control() if f["type"] == "reply.final"]
    assert finals == ["You said: what is the weather"]
    assert bridge.audio() == reply_ogg
    assert bridge.gateway.sent == []
    assert "error" not in bridge.types()


def test_voice_turns_on_an_openai_compatible_server_carry_the_conversation(
    reply_ogg: bytes,
) -> None:
    asked: list[list[dict[str, str]]] = []

    def chat_server(request: httpx.Request) -> httpx.Response:
        messages = json.loads(request.content)["messages"]
        asked.append(messages)
        reply = f"Answer {len(asked)}."
        chunk = {"choices": [{"delta": {"content": reply}, "finish_reason": "stop"}]}
        return httpx.Response(200, content=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n")

    chat_http = httpx.AsyncClient(transport=httpx.MockTransport(chat_server))
    agent = OpenAIAgent(
        chat_http, OpenAISettings(base_url="http://llm/v1", model="tiny"), name="Jarvis"
    )
    bridge = Bridge(reply_ogg, agent=agent)

    async def voice_turn(turn: str) -> None:
        await bridge.turns.begin(
            TurnBegin(turn=turn, payload=TurnBeginPayload(mode=TurnMode.VOICE))
        )
        await bridge.turns.receive_audio(
            AudioHeader(turn=turn, seq=0, final=True, mime="audio/mp4"), b"m4a-bytes"
        )
        await bridge.turns.wait()

    async def scenario() -> None:
        await bridge.watch()
        await voice_turn("t-1")
        await voice_turn("t-2")
        await bridge.http.aclose()
        await chat_http.aclose()

    asyncio.run(scenario())

    finals = [f["payload"]["text"] for f in bridge.control() if f["type"] == "reply.final"]
    assert finals == ["Answer 1.", "Answer 2."]
    assert [m["content"] for m in asked[1][1:]] == [
        "what is the weather",
        "Answer 1.",
        "what is the weather",
    ]
    assert bridge.gateway.sent == []
    assert "error" not in bridge.types()


def test_full_voice_turn_transcribes_then_answers(reply_ogg: bytes) -> None:
    bridge = Bridge(reply_ogg)
    stream_reply(bridge.gateway, "Rain later.")

    async def scenario() -> None:
        await bridge.watch()
        await bridge.turns.begin(
            TurnBegin(turn="t-1", payload=TurnBeginPayload(mode=TurnMode.VOICE))
        )
        await bridge.turns.receive_audio(
            AudioHeader(turn="t-1", seq=0, final=True, mime="audio/mp4"), b"m4a-bytes"
        )
        await bridge.turns.wait()
        await bridge.http.aclose()

    asyncio.run(scenario())

    assert bridge.gateway.params("chat.send")["message"] == "what is the weather"
    assert b"Content-Type: audio/mp4" in bridge.speech_requests[0].read()
    assert "transcript" in bridge.types()
    assert bridge.audio() == reply_ogg


def test_forced_tts_failure_still_yields_final_text(reply_ogg: bytes) -> None:
    bridge = Bridge(reply_ogg, tts_status=503)
    stream_reply(bridge.gateway, "Here is your answer.")

    run_turn(bridge, text_turn())

    control = bridge.control()
    final = next(f for f in control if f["type"] == "reply.final")
    error = next(f for f in control if f["type"] == "error")
    assert final["payload"]["text"] == "Here is your answer."
    assert control.index(final) < control.index(error)
    assert error["payload"]["code"] == "tts_failed"
    assert control[-1]["payload"]["phase"] == "idle"


def test_abort_mid_turn_sends_chat_abort_for_the_run(reply_ogg: bytes) -> None:
    bridge = Bridge(reply_ogg)

    async def scenario() -> None:
        await bridge.watch()
        await bridge.turns.begin(text_turn("start a long job"))
        while "chat.send" not in bridge.gateway.methods():
            await asyncio.sleep(0)
        await asyncio.sleep(0)
        await bridge.turns.abort("t-1")
        await bridge.http.aclose()

    asyncio.run(scenario())

    abort = bridge.gateway.params("chat.abort")
    assert abort["sessionKey"] == SESSION
    assert abort["runId"] == bridge.gateway.params("chat.send")["idempotencyKey"]
    assert "reply.final" not in bridge.types()


def test_planted_secrets_never_reach_the_browser(reply_ogg: bytes) -> None:
    bridge = Bridge(reply_ogg)
    planted = "sk-live-abcdefghijklmnop1234"
    stream_reply(
        bridge.gateway,
        f"Your key is {planted} and the gateway token is {TOKEN}.",
        tool_args={"cmd": f"curl -H 'Authorization: Bearer {planted}' https://api"},
    )

    run_turn(bridge, text_turn())

    sent = "".join(f for f in bridge.sink.frames if isinstance(f, str))
    assert planted not in sent
    assert TOKEN not in sent
    assert "curl" not in sent
    assert "[redacted]" in sent


def test_a_page_that_leaves_mid_turn_does_not_stop_the_agent(reply_ogg: bytes) -> None:
    """The slice's exit test, in-process: leave mid-turn, come back to the reply."""
    bridge = Bridge(reply_ogg)
    stream_reply(bridge.gateway, "Sunny", "Sunny and warm.")

    async def scenario() -> None:
        await bridge.watch()
        await bridge.turns.begin(text_turn())
        bridge.audience.leave(bridge.sink)
        await bridge.turns.wait()
        await bridge.http.aclose()

    asyncio.run(scenario())

    assert "chat.abort" not in bridge.gateway.methods()
    assert bridge.types() == []
    record = bridge.audience.record
    assert record is not None
    assert (record.heard, record.reply, record.answered) == (
        "what is the weather",
        "Sunny and warm.",
        True,
    )
    assert record.phase == "idle"


def test_a_reply_missed_while_away_plays_on_return(reply_ogg: bytes) -> None:
    """Slice 2's exit test, in-process: away for the reply, then press play."""
    bridge = Bridge(reply_ogg)
    stream_reply(bridge.gateway, "Sunny and warm.")
    returned = RecordingSink()

    async def scenario() -> int:
        await bridge.turns.begin(text_turn())
        await bridge.turns.wait()
        await bridge.http.aclose()
        kept = bridge.last_reply.segments("t-1")
        return await replay_reply(BrowserChannel(returned, Redactor()), "t-1", kept)

    assert asyncio.run(scenario()) == 1
    record = bridge.audience.record
    assert record is not None and record.spoken == 1
    frames = [decode_audio_frame(f) for f in returned.frames if isinstance(f, bytes)]
    assert b"".join(payload for _, payload in sorted(frames, key=lambda f: f[0].seq)) == reply_ogg
    [caption] = [json.loads(f) for f in returned.frames if isinstance(f, str)]
    assert caption["payload"]["text"] == "Sunny and warm."
