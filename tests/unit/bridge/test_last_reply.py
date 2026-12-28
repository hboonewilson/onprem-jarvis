"""Tests for the latest reply's spoken sentences, kept for a page to play again."""

from __future__ import annotations

import asyncio
import json

import pytest

from onprem_jarvis.bridge.channel import BrowserChannel
from onprem_jarvis.bridge.last_reply import LastReply
from onprem_jarvis.bridge.redaction import Redactor
from onprem_jarvis.bridge.turn_speech import replay_reply
from onprem_jarvis.protocol import decode_audio_frame

from .fake_turn_deps import RecordingSink


def kept(*parts: tuple[str, bytes], turn: str = "t-1", max_bytes: int = 1024) -> LastReply:
    last = LastReply(max_bytes=max_bytes)
    last.begin(turn)
    for index, (caption, audio) in enumerate(parts):
        last.caption(turn, index, caption)
        last.keep(turn, audio)
    return last


def replay(last: LastReply, turn: str = "t-1") -> tuple[int, RecordingSink]:
    sink = RecordingSink()
    channel = BrowserChannel(sink, Redactor(), audio_chunk_bytes=4)
    sent = asyncio.run(replay_reply(channel, turn, last.segments(turn)))
    return sent, sink


def test_before_any_reply_nothing_is_kept() -> None:
    assert LastReply().segments("t-1") == []


def test_each_sentence_is_kept_with_its_caption() -> None:
    last = kept(("Hello.", b"OggS1"), ("Bye.", b"OggS2"))

    assert [(s.text, s.audio) for s in last.segments("t-1")] == [
        ("Hello.", b"OggS1"),
        ("Bye.", b"OggS2"),
    ]


def test_another_turns_sentences_are_not_kept() -> None:
    last = kept(("Hello.", b"OggS1"))

    last.caption("t-0", 1, "Old.")
    last.keep("t-0", b"OggS0")

    assert len(last.segments("t-1")) == 1
    assert last.segments("t-0") == []


def test_a_new_turn_replaces_the_last_reply() -> None:
    last = kept(("Hello.", b"OggS1"))

    last.begin("t-2")

    assert last.segments("t-1") == []
    assert last.segments("t-2") == []


def test_clear_forgets_the_reply() -> None:
    last = kept(("Hello.", b"OggS1"))

    last.clear()

    assert last.segments("t-1") == []


def test_a_reply_too_large_to_keep_is_let_go(logs: pytest.LogCaptureFixture) -> None:
    last = kept(("One.", b"x" * 6), ("Two.", b"y" * 6), ("Three.", b"z" * 6), max_bytes=10)

    assert last.segments("t-1") == []
    assert "bridge.reply.audio.dropped" in logs.messages


def test_replay_sends_each_caption_then_its_audio_then_the_end(
    logs: pytest.LogCaptureFixture,
) -> None:
    sent, sink = replay(kept(("Hello.", b"OggS1"), ("Bye.", b"OggS2")))

    assert sent == 2
    order = ["caption" if isinstance(f, str) else "audio" for f in sink.frames]
    assert order == ["caption", "audio", "audio", "caption", "audio", "audio", "audio"]
    captions = [json.loads(f)["payload"] for f in sink.frames if isinstance(f, str)]
    assert captions == [{"segment": 0, "text": "Hello."}, {"segment": 1, "text": "Bye."}]
    headers = [decode_audio_frame(f)[0] for f in sink.frames if isinstance(f, bytes)]
    assert headers[-1].final
    assert {h.turn for h in headers} == {"t-1"}
    assert "bridge.reply.replayed" in logs.messages


def test_replay_of_a_reply_no_longer_kept_sends_nothing() -> None:
    sent, sink = replay(kept(("Hello.", b"OggS1")), turn="t-0")

    assert sent == 0
    assert sink.frames == []
