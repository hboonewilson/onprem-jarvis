"""The speech service's HTTP surface: OpenAI-shaped routes over a SpeechEngine.

```text
POST /v1/audio/transcriptions   multipart `file` -> {"text": ...}
POST /v1/audio/speech           {"text" | "input", "voice"?} -> audio/ogg
POST /v1/audio/speech/segments  same body -> one Ogg file per unit, streamed
GET  /health                    process is up
GET  /ready                     every asset the scripts need is present
```

Errors are `{"error": {"code", "message", "retryable"}}`, shaped in
`onprem_jarvis.speech.errors`. Request bodies, audio and transcripts are never logged
or echoed back, only sizes and codes. See
`docs/design/design-speech-http-api.md`.

Every route but `/health` requires the shared bearer token when one is
configured; `onprem_jarvis.speech.auth` holds that gate. A body that declares more
than its route allows is refused 413 before it is buffered, by
`onprem_jarvis.speech.body_limit`; the limits below are the backstop for a chunked
request that declares no length.

No `from __future__ import annotations` here: FastAPI resolves endpoint
annotations through the endpoint's globals, and `@traced` endpoints carry the
observability module's globals, so string annotations would not resolve.
"""

import asyncio
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Annotated, Final

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from onprem_jarvis.core.observability import get_logger, log_fields, traced
from onprem_jarvis.core.text_prep import prepare_for_speech
from onprem_jarvis.speech.auth import TokenGate, client_of
from onprem_jarvis.speech.body_limit import BodyLimit
from onprem_jarvis.speech.cancellation import run_cancellable
from onprem_jarvis.speech.config import SpeechConfig
from onprem_jarvis.speech.engine.base import Segment, SpeechEngine
from onprem_jarvis.speech.errors import (
    INVALID_REQUEST,
    ErrorKind,
    RejectedError,
    error_response,
    kind_of,
)
from onprem_jarvis.speech.exceptions import EngineFailedError, SpeechError
from onprem_jarvis.speech.readiness import ReadinessProbe
from onprem_jarvis.speech.segments import framed, stream_segments
from onprem_jarvis.speech.tracing import SpeechTracing

logger = get_logger(__name__)

#: Far past OpenAI's 4096: the bridge sends the whole agent reply and this
#: service shortens it to `max_spoken_chars`. A hard bound still caps the
#: shaping work per request (`text_prep` is linear; ~10 ms at this size).
MAX_INPUT_CHARS: Final = 64 * 1024
#: Bound on a JSON body, checked on `Content-Length` before it is buffered.
#: Eight bytes per allowed character covers UTF-8 and `\uXXXX` escaping, so
#: only a body that `MAX_INPUT_CHARS` would reject anyway is refused here.
MAX_JSON_BODY_BYTES: Final = 8 * MAX_INPUT_CHARS
#: Multipart framing around the audio: headers, boundaries and other fields.
#: Allowed on top of `max_upload_bytes` so the pre-check stays coarse and the
#: handler's own count of the audio bytes remains the exact limit.
_MULTIPART_OVERHEAD_BYTES: Final = 8 * 1024
_MAX_VOICE_CHARS: Final = 64
TRANSCRIPTIONS_PATH: Final = "/v1/audio/transcriptions"
SPEECH_PATH: Final = "/v1/audio/speech"
SEGMENTS_PATH: Final = "/v1/audio/speech/segments"
OGG_MEDIA_TYPE: Final = "audio/ogg"
#: Length-prefixed Ogg/Opus files; see `onprem_jarvis.speech.segments`.
SEGMENTS_MEDIA_TYPE: Final = "application/vnd.jarvis.ogg-segments"
_UNKNOWN_MIME: Final = "application/octet-stream"


class SpeechRequest(BaseModel):
    """Body of `POST /v1/audio/speech`.

    Accepts the spec's `text` and OpenAI's `input`, so either kind of client
    works. Other OpenAI fields (`model`, `response_format`) are ignored: the
    output is always Ogg/Opus.
    """

    model_config = ConfigDict(extra="ignore")

    text: str = Field(
        validation_alias=AliasChoices("text", "input"), min_length=1, max_length=MAX_INPUT_CHARS
    )
    voice: str | None = Field(default=None, max_length=_MAX_VOICE_CHARS)


class SpeechRoutes:
    """Route handlers, bound to their collaborators.

    Args:
        config: Limits, voices and the spoken-length cap.
        engine: Does the transcription and synthesis.
        readiness: Answers `/ready`.
    """

    def __init__(
        self, config: SpeechConfig, engine: SpeechEngine, readiness: ReadinessProbe
    ) -> None:
        self._config = config
        self._engine = engine
        self._readiness = readiness

    def health(self) -> dict[str, str]:
        """Report that the process is up. Does no I/O."""
        return {"status": "ok"}

    def ready(self) -> JSONResponse:
        """Report readiness: 200 when every check passes, 503 otherwise."""
        report = self._readiness.check()
        status = 200 if report.ready else 503
        return JSONResponse({"ready": report.ready, "checks": report.checks}, status_code=status)

    @traced
    def transcriptions(self, file: Annotated[UploadFile, File()]) -> dict[str, str]:
        """Transcribe an uploaded recording.

        Raises:
            RejectedError: If the upload exceeds the size limit.
        """
        limit = self._config.max_upload_bytes
        audio = file.file.read(limit + 1)
        if len(audio) > limit:
            raise RejectedError(
                f"Audio upload exceeds {limit} bytes. Send a shorter recording, or raise "
                "SPEECH_MAX_UPLOAD_BYTES.",
                ErrorKind(413, "audio_too_large", retryable=False),
            )
        return {"text": self._engine.transcribe(audio, file.content_type or _UNKNOWN_MIME)}

    @traced
    async def speech(self, request: SpeechRequest, http: Request) -> Response:
        """Shape the text for speech and return it as Ogg/Opus.

        Rendering runs in a thread. If the caller disconnects first (the bridge
        abandoned the turn), the engine is asked to stop.

        Raises:
            RejectedError: If the voice is unknown or nothing speakable remains.
        """
        voice, spoken = await self._prepare(request)

        def render(cancel: threading.Event) -> bytes:
            return b"".join(self._engine.synthesize(spoken, voice, cancel))

        audio = await run_cancellable(render, http.is_disconnected)
        return Response(content=audio, media_type=OGG_MEDIA_TYPE)

    @traced
    async def speech_segments(self, request: SpeechRequest, http: Request) -> Response:
        """As `speech`, but stream each unit's Ogg/Opus file as soon as it is rendered.

        Errors before the first segment are ordinary error responses; after
        it, the stream ends without its end record (`onprem_jarvis.speech.segments`).

        Raises:
            RejectedError: If the voice is unknown or nothing speakable remains.
            EngineFailedError: If the engine finished without a segment.
        """
        voice, spoken = await self._prepare(request)

        def work(on_segment: Callable[[Segment], None], cancel: threading.Event) -> None:
            self._engine.synthesize_segments(spoken, voice, on_segment, cancel)

        segments = stream_segments(work, http.is_disconnected)
        first = await anext(segments, None)
        if first is None:
            raise EngineFailedError("The speech engine finished without producing any audio.")
        return StreamingResponse(framed(first, segments), media_type=SEGMENTS_MEDIA_TYPE)

    async def _prepare(self, request: SpeechRequest) -> tuple[str, str]:
        """The voice to use and the text to speak, or a rejection."""
        voice = request.voice or self._config.default_voice
        if voice not in self._config.voices:
            raise RejectedError(
                f"Voice {voice!r} is not available. Use one of: {', '.join(self._config.voices)}.",
                ErrorKind(400, "invalid_voice", retryable=False),
            )
        # Off the event loop: up to MAX_INPUT_CHARS of regex work.
        spoken = await asyncio.to_thread(
            prepare_for_speech, request.text, self._config.max_spoken_chars
        )
        if not spoken:
            raise RejectedError(
                "Nothing speakable remains once Markdown, code, tables, paths and long URLs "
                "are removed. Send prose.",
                ErrorKind(400, "no_speakable_text", retryable=False),
            )
        logger.info(
            "speech.text.prepared",
            extra=log_fields(input_chars=len(request.text), spoken_chars=len(spoken)),
        )
        return voice, spoken


def body_limits(config: SpeechConfig) -> dict[str, int]:
    """The largest request body each route may declare, for the pre-check.

    Args:
        config: Validated service settings; only the upload limit is used.

    Returns:
        A mapping of path to maximum `Content-Length` in bytes.
    """
    return {
        TRANSCRIPTIONS_PATH: config.max_upload_bytes + _MULTIPART_OVERHEAD_BYTES,
        SPEECH_PATH: MAX_JSON_BODY_BYTES,
        SEGMENTS_PATH: MAX_JSON_BODY_BYTES,
    }


def _add_middleware(app: FastAPI, config: SpeechConfig) -> None:
    """Wrap the app: tracing outermost, then the token gate, then the body limit.

    The body limit is innermost on purpose, so an unauthenticated caller is
    still told 401 first and the size of its body never decides what it learns.
    """
    app.add_middleware(BodyLimit, limits=body_limits(config))
    app.add_middleware(TokenGate, token=config.api_token)
    app.add_middleware(SpeechTracing)


def create_app(
    config: SpeechConfig,
    engine: SpeechEngine,
    readiness: ReadinessProbe,
    on_startup: Callable[[], None] | None = None,
) -> FastAPI:
    """Build the speech service application.

    Args:
        config: Validated service settings.
        engine: The engine to serve.
        readiness: The probe behind `/ready`.
        on_startup: Start background initialization when served, not when built.
    Returns:
        A FastAPI app ready to hand to uvicorn.
    """

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if on_startup is not None:
            threading.Thread(target=on_startup, name="speech-startup", daemon=True).start()
        yield

    routes = SpeechRoutes(config, engine, readiness)
    app = FastAPI(title="Jarvis speech", version="0.1.0", lifespan=lifespan)
    _add_middleware(app, config)
    app.add_api_route("/health", routes.health, methods=["GET"])
    app.add_api_route("/ready", routes.ready, methods=["GET"])
    app.add_api_route(TRANSCRIPTIONS_PATH, routes.transcriptions, methods=["POST"])
    app.add_api_route(SPEECH_PATH, routes.speech, methods=["POST"], response_class=Response)
    app.add_api_route(
        SEGMENTS_PATH,
        routes.speech_segments,
        methods=["POST"],
        response_class=StreamingResponse,
    )
    app.add_exception_handler(SpeechError, _speech_error_response)
    app.add_exception_handler(RequestValidationError, _validation_error_response)
    return app


async def _speech_error_response(request: Request, error: Exception) -> JSONResponse:
    """Turn a SpeechError into a structured, logged response."""
    return _error_response(request, kind_of(error), str(error), type(error).__name__)


async def _validation_error_response(request: Request, error: Exception) -> JSONResponse:
    """Report a malformed request without echoing its body."""
    assert isinstance(error, RequestValidationError)
    # Location and reason only: pydantic's `input` field would echo user text.
    message = "; ".join(
        f"{'.'.join(str(part) for part in detail['loc'])}: {detail['msg']}"
        for detail in error.errors()
    )
    return _error_response(request, INVALID_REQUEST, message, type(error).__name__)


def _error_response(
    request: Request, kind: ErrorKind, message: str, error_type: str
) -> JSONResponse:
    """Report a failed request, attributed to the caller the token gate named."""
    return error_response(
        kind,
        message,
        path=request.url.path,
        error_type=error_type,
        client=client_of(request),
    )
