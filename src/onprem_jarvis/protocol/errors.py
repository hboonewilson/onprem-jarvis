"""The `error` frame's codes the bridge sends.

A code is machine-readable: the page picks its next step from it
(`web/core/state.js` compares the `*_unavailable` ones), and the turn's
timeline records it as the outcome. The values are the wire contract; renaming
a member is free, changing a value is a protocol change.

`ErrorPayload.code` stays a plain string on the wire, so a page never rejects
a frame over a code it does not know.
"""

from __future__ import annotations

from enum import StrEnum


class ErrorCode(StrEnum):
    """Why the bridge refused a frame or ended a turn."""

    #: A frame was malformed or not allowed now.
    PROTOCOL = "protocol"
    #: The page speaks another protocol version; it should reload.
    VERSION = "version"
    #: A voice recording was over the size cap.
    AUDIO_TOO_LARGE = "audio_too_large"
    #: The bridge itself failed; the turn can be retried.
    INTERNAL = "internal"
    #: The agent could not be reached. The value predates the agent seam.
    AGENT_UNAVAILABLE = "gateway_unavailable"
    #: The agent's run was aborted.
    AGENT_ABORTED = "agent_aborted"
    #: The agent's run ended without a reply.
    AGENT_FAILED = "agent_failed"
    #: Transcription failed.
    STT_FAILED = "stt_failed"
    #: Transcription heard no words.
    STT_EMPTY = "stt_empty"
    #: Synthesis failed; the reply text is complete.
    TTS_FAILED = "tts_failed"
    #: The skills could not be listed.
    SKILLS_UNAVAILABLE = "skills_unavailable"
    #: The Files tab cannot show that folder.
    FILES_UNAVAILABLE = "files_unavailable"
    #: That reply's audio is no longer kept.
    REPLAY_UNAVAILABLE = "replay_unavailable"
    #: The bridge will not take that attachment: too large, or no room. The
    #: client did nothing wrong, so the message is shown to the user as it is.
    ATTACHMENT_REFUSED = "attachment_refused"
