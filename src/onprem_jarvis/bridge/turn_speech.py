"""Speaks one reply to the browser, segment by segment, as speech renders it.

Delivery streams complete segments; the browser buffers the whole reply.
Timing-only shadow experiments never change the playback gate.
"""

from __future__ import annotations

from collections.abc import Callable
from time import monotonic

from onprem_jarvis.bridge.startup_shadow import DeliveryShadow
from onprem_jarvis.bridge.turn_ports import (
    ReplyAudioSink,
    ReplyChannel,
    SpeechSegment,
    TurnError,
    TurnSpeech,
    reply_segments,
)
from onprem_jarvis.core.observability import get_logger, log_fields, traced
from onprem_jarvis.protocol import ErrorCode, ReplySegment, ReplySegmentPayload

logger = get_logger(__name__)


async def speak_reply(
    speech: TurnSpeech,
    channel: ReplyChannel,
    turn: str,
    text: str,
    *,
    mark: Callable[[str], None],
) -> int:
    """Synthesize `text` and send each segment to the browser as it arrives.

    Args:
        speech: The speech service.
        channel: Where the audio goes.
        turn: The turn being answered.
        text: The redacted reply text.
        mark: Records `synthesized` and `audio_sent` at the first segment, and
            `audio_complete` once the browser has been told the reply ended.

    Returns:
        The segments sent; 0 when the reply had nothing speakable.

    Raises:
        TurnError: `tts_failed`, before any audio or part-way. Part-way, the
            browser is first told the audio ended, so it plays what it has.
    """
    audio = channel.reply_audio(turn)
    shadow = DeliveryShadow(monotonic, turn)
    total_bytes = frames = 0
    try:
        async for segment in reply_segments(speech, text):
            if audio.segments == 0:
                mark("synthesized")
            sent = await send_segment(channel, audio, turn, segment)
            shadow.receive(segment.audio)
            if audio.segments == 1:
                mark("audio_sent")
            frames, total_bytes = frames + sent, total_bytes + len(segment.audio)
            logger.info(
                "bridge.turn.segment.sent",
                extra=log_fields(
                    turn=turn,
                    segment=audio.segments - 1,
                    audio_bytes=len(segment.audio),
                    frames=sent,
                ),
            )
    except TurnError as error:
        if audio.segments == 0:
            raise
        await audio.end()
        raise TurnError(
            ErrorCode.TTS_FAILED,
            "Speech stopped part-way; the reply text is complete.",
            retryable=False,
        ) from error
    if audio.segments:
        await audio.end()
        mark("audio_complete")
        shadow.finish(turn)
        logger.info(
            "bridge.turn.spoken",
            extra=log_fields(
                turn=turn, segments=audio.segments, audio_bytes=total_bytes, frames=frames
            ),
        )
    return audio.segments


async def send_segment(
    channel: ReplyChannel, audio: ReplyAudioSink, turn: str, segment: SpeechSegment
) -> int:
    """Send one sentence: its caption, through the channel's redaction, then its audio.

    Returns:
        The audio frames sent.
    """
    caption = ReplySegmentPayload(segment=audio.segments, text=segment.text)
    await channel.send(ReplySegment(turn=turn, payload=caption))
    return await audio.send_segment(segment.audio)


@traced
async def replay_reply(channel: ReplyChannel, turn: str, segments: list[SpeechSegment]) -> int:
    """Send a kept reply's sentences to one page, as a live reply is sent.

    Returns:
        The sentences sent; 0 when there were none to send.
    """
    if not segments:
        return 0
    audio = channel.reply_audio(turn)
    for segment in segments:
        await send_segment(channel, audio, turn, segment)
    await audio.end()
    total = sum(len(s.audio) for s in segments)
    logger.info(
        "bridge.reply.replayed",
        extra=log_fields(turn=turn, segments=len(segments), audio_bytes=total),
    )
    return len(segments)
