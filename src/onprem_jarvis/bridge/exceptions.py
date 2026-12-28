"""Exceptions raised by the bridge.

Everything here derives from a `onprem_jarvis.core.exceptions` base, so callers can
catch by category (`UpstreamError`) or by cause (`GatewayCapabilityError`).
"""

from __future__ import annotations

from onprem_jarvis.core.exceptions import JarvisError, UpstreamError


class AgentError(UpstreamError):
    """The agent backend failed, refused, or could not be reached."""


class GatewayError(AgentError):
    """The OpenClaw gateway failed, refused, or behaved unexpectedly."""


class GatewayConnectionError(GatewayError):
    """The gateway connection could not be opened, or dropped mid-operation."""


class GatewayCapabilityError(GatewayError):
    """`hello-ok` did not advertise a method or event the bridge depends on."""


class GatewayRequestError(GatewayError):
    """A gateway RPC returned `ok: false`.

    Args:
        method: The RPC method that failed, e.g. `chat.send`.
        code: The gateway's error code, e.g. `FORBIDDEN`.
        message: The gateway's error message.
        retryable: Whether the gateway marked the failure retryable.
    """

    def __init__(self, method: str, *, code: str, message: str, retryable: bool) -> None:
        super().__init__(
            f"Gateway rejected '{method}' with {code}: {message}. "
            f"{'It is marked retryable. ' if retryable else ''}"
            f"Check the token's scopes (operator.read + operator.write) and the request params."
        )
        self.method = method
        self.code = code
        self.retryable = retryable


class SpeechClientError(UpstreamError):
    """The speech service failed or was unreachable."""


class TranscriptionError(SpeechClientError):
    """Speech-to-text failed. The user can retry the turn."""


class SynthesisError(SpeechClientError):
    """Text-to-speech failed. The reply text is still authoritative."""


class NothingToSpeakError(SpeechClientError):
    """The reply had nothing speakable (only code, tables or links): not a failure."""


class AttachmentRefusedError(JarvisError):
    """The bridge will not take that file: it is too large, or there is no room.

    Distinct from `ProtocolError`, which means the client broke the contract.
    This one means the client did everything right and the answer is still no,
    so the message is shown to the user rather than logged as a defect
    (`onprem_jarvis.bridge.attachment_limits` writes them).
    """


class BrowserDisconnectedError(JarvisError):
    """The browser's WebSocket closed while the bridge was sending to it."""


class HistoryError(JarvisError):
    """The turn history's database failed; the turn itself is unaffected."""
