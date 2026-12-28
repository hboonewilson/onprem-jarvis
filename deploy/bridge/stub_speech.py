"""A stub speech service for exercising the bridge without the GPU models.

Speaks the same HTTP contract as `onprem_jarvis.speech` (see deploy/speech/RUNBOOK.md):

    POST /v1/audio/transcriptions   multipart audio -> {"text": STUB_TRANSCRIPT}
    POST /v1/audio/speech           {"text","voice"} -> the fixture Ogg/Opus file
    GET  /health, /ready            200

Stdlib only, so it runs anywhere the bridge does:

    python deploy/bridge/stub_speech.py --port 8090
    python deploy/bridge/stub_speech.py --port 8090 --fail-tts   # force TTS 503s
    python deploy/bridge/stub_speech.py --port 8090 --token "$SPEECH_API_TOKEN"

With `--token` it refuses every route but `/health` without the matching
bearer token, like the real service. Use it to prove a bridge end to end
before pointing it at the GPU host.
"""

from __future__ import annotations

import argparse
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STUB_TRANSCRIPT = "This is the stub speech service."
DEFAULT_OGG = Path(__file__).with_name("stub_reply.ogg")


def make_handler(ogg: bytes, *, fail_tts: bool, token: str = "") -> type[BaseHTTPRequestHandler]:
    """Build a request handler serving `ogg` for every synthesis request."""

    class StubSpeechHandler(BaseHTTPRequestHandler):
        def _refused(self) -> bool:
            """Answer 401 unless the request carries the expected bearer token."""
            if not token or self.path == "/health":
                return False
            if self.headers.get("Authorization", "") == f"Bearer {token}":
                return False
            body = b'{"error":{"code":"unauthorized","retryable":false}}'
            self._reply(HTTPStatus.UNAUTHORIZED, body, "application/json")
            return True

        def do_GET(self) -> None:
            if self._refused():
                pass
            elif self.path in ("/health", "/ready"):
                self._reply(HTTPStatus.OK, b'{"ok":true}', "application/json")
            else:
                self._reply(HTTPStatus.NOT_FOUND, b'{"error":"not found"}', "application/json")

        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            if self._refused():
                pass
            elif self.path == "/v1/audio/transcriptions":
                body = json.dumps({"text": STUB_TRANSCRIPT}).encode()
                self._reply(HTTPStatus.OK, body, "application/json")
            elif self.path == "/v1/audio/speech" and fail_tts:
                body = b'{"error":{"code":"stub_tts_failure"}}'
                self._reply(HTTPStatus.SERVICE_UNAVAILABLE, body, "application/json")
            elif self.path == "/v1/audio/speech":
                self._reply(HTTPStatus.OK, ogg, "audio/ogg")
            else:
                self._reply(HTTPStatus.NOT_FOUND, b'{"error":"not found"}', "application/json")

        def _reply(self, status: HTTPStatus, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return StubSpeechHandler


def main() -> None:
    """Parse arguments and serve until interrupted."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--ogg", type=Path, default=DEFAULT_OGG)
    parser.add_argument("--fail-tts", action="store_true", help="answer synthesis with 503")
    parser.add_argument(
        "--token", default="", help="require this bearer token, as the real service does"
    )
    args = parser.parse_args()
    handler = make_handler(args.ogg.read_bytes(), fail_tts=args.fail_tts, token=args.token)
    ThreadingHTTPServer((args.host, args.port), handler).serve_forever()


if __name__ == "__main__":
    main()
