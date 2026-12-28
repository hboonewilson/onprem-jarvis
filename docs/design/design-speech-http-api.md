# Speech service HTTP contract

Consumer: the bridge's `speech_client`, which talks to it over HTTP and must
not import `onprem_jarvis.speech`. `src/onprem_jarvis/protocol/` covers only the browser wire
protocol, so this contract is defined here.

Base URL on the GPU host: `http://127.0.0.1:8090` (`SPEECH_PORT`); from
another machine, `https://gpu-host.<tailnet>.ts.net:8443` via `tailscale serve`
(`deploy/speech/RUNBOOK.md` section 6).

When `SPEECH_API_TOKEN` is set, every route but `/health` needs
`Authorization: Bearer <token>`, loopback included. Callers name themselves in
`X-Jarvis-Client` for log attribution; tracing headers are in
`design-speech-tracing.md`.

## `POST /v1/audio/transcriptions`

`multipart/form-data` with field **`file`**, the audio exactly as recorded.
Its part `Content-Type` must be the MIME type the browser reported (e.g.
`audio/webm;codecs=opus`, or `audio/mp4` on iOS); do not relabel it. Other
fields (OpenAI's `model`) are ignored.

```json
200 {"text": "turn the lights off"}
```

`text` may be empty when nothing was said. Uploads over
`SPEECH_MAX_UPLOAD_BYTES` (25 MiB) get 413 — `request_too_large` when the
request declared its size, `audio_too_large` when it did not. See
*Two ways to be too large* below.

## `POST /v1/audio/speech`

```json
{"text": "Reply text, Markdown allowed.", "voice": "Aiden"}
```

- `text` (or OpenAI's `input`): 1 to 65,536 chars. OpenAI caps this at 4096, but the
  bridge sends whole agent replies and the service shortens them to
  `MAX_SPOKEN_CHARS` itself, so a long reply is still spoken.
- `voice`: optional, default `TTS_VOICE`; must be in `SPEECH_VOICES`
  (`Aiden`, `Ryan`), else 400 `invalid_voice`. OpenAI voice names are not
  accepted.
- `model`, `response_format`: ignored. Output is always Ogg/Opus.

`200`, `Content-Type: audio/ogg`, body is a complete mono 48 kHz Ogg/Opus file.

**Send the full reply text.** The service runs `text_prep` itself: it strips
Markdown, code blocks, tables, raw paths and long URLs, then caps the result at
`MAX_SPOKEN_CHARS` on a sentence boundary. If nothing speakable remains, it
returns 400 `no_speakable_text`. That is not a failure of the turn: the text
reply still goes to the browser.

## `POST /v1/audio/speech/segments`

Same body, voices, text shaping and errors as `/v1/audio/speech`, but the
reply is streamed one synthesis unit (about a sentence) at a time, each as
soon as Qwen has rendered it, so the first can play while the rest render.
Units, budgets and pauses are in `design-speech-synthesis-units.md`; each unit
carries its trailing pause.

`200`, `Content-Type: application/vnd.jarvis.ogg-segments`, body:

```text
| uint32 BE text length | UTF-8 text | uint32 BE audio length | mono 48 kHz Ogg/Opus | ... | 0x00000000 |
```

- Each record is one segment: **what it says** (as shaped for speech, for
  captions) and **its audio**, a complete Ogg/Opus file.
- A **zero text length ends** a stream that finished.
- A failure **before the first segment** is an ordinary error response (table
  below). **After** it, the status is already sent, so the stream simply stops
  without the end record; the service logs `speech.segments.failed`. A reader
  must treat a missing end record as a failure and keep what it already has.
- The client closing the connection cancels the rest of the synthesis.
- The cold engine (`SPEECH_ENGINE=cold`) streams its single file as one segment.

## `GET /health`, `GET /ready`

```json
200 {"status": "ok"}
200 | 503 {"ready": true, "checks": {"interpreter": true, "whisper_model": true, ...}}
```

`/ready` means every asset the scripts need exists (interpreter, scripts, both
checkpoints, `/dev/nvidia0`, work dir) and, with the resident engine, that the
`worker` has loaded and is alive (`design-speech-resident-worker.md`).

## Errors

Every failure has the same shape:

```json
{"error": {"code": "gpu_busy", "message": "what happened and what to try", "retryable": true}}
```

| Status | `code` | `retryable` | Meaning |
| --- | --- | --- | --- |
| 400 | `invalid_voice`, `no_speakable_text`, `invalid_input` | false | Caller error |
| 401 | `unauthorized` | false | Token missing or wrong |
| 413 | `request_too_large` | false | `Content-Length` over the route's limit; refused before any of the body is read |
| 413 | `audio_too_large` | false | The buffered audio is over `SPEECH_MAX_UPLOAD_BYTES`; the backstop for a request that declared no length |
| 422 | `invalid_request` | false | Malformed body; message names fields, never echoes input |
| 502 | `engine_failed` | true | A reference script exited non-zero, or the worker failed or died |
| 503 | `gpu_busy` | true | Queued past `SPEECH_GPU_WAIT_S` |
| 499 | `cancelled` | false | The client hung up; nobody reads it |
| 504 | `engine_timeout` | true | A script or worker request ran past its timeout and was killed |
| 500 | `speech_error` | false | Unclassified; a bug |

## Two ways to be too large

Both are 413, and the difference is **when** the service found out.

`BodyLimit` (`speech/body_limit.py`) is plain ASGI middleware that reads
`Content-Length` and answers **`request_too_large`** without ever calling
`receive`. Nothing is buffered: no temporary file for a multipart upload, no
JSON body in memory. Its per-route limits come from `body_limits()` —
`SPEECH_MAX_UPLOAD_BYTES` plus a small multipart framing allowance for
`/v1/audio/transcriptions`, and a byte bound derived from `MAX_INPUT_CHARS`
for the two synthesis routes. The allowance is why this check is deliberately
coarse: it refuses the obviously oversized and leaves the exact limit to the
handler.

A **chunked** request declares no `Content-Length`, and a missing, malformed
or negative value is treated the same way, so the middleware lets it through
rather than guessing. The handler's own check then runs after the body has
been buffered and answers **`audio_too_large`** on the exact count of audio
bytes. That path is the backstop, and it is the only one that can spend disk
or RAM before refusing — which is the tech-debt entry about Starlette spooling
multipart uploads whole.

So: `request_too_large` means *you told us it was too big*;
`audio_too_large` means *we had to read it to find out*. A caller that sets
`Content-Length` — which the bridge's `speech_client` does — will only ever
see the first.

The token gate runs **outside** the body limit, so an unauthenticated caller
is told 401 first and the size of its body never changes what it learns.

## Latency to budget for (measured, spec § *Measured on the GPU host*)

Resident engine (default): STT ≈ 0.26 s; TTS about 0.62 s per second of
speech with the predictor CUDA graph, about 16 s at the 400-char cap. A request's worst case in the service is
`SPEECH_GPU_WAIT_S` + its timeout (30 + 30 s for STT, 30 + 90 s for TTS by
default). Set client timeouts above that, or the client gives up on work the
service is still doing and never sees its error. The bridge uses 75 s and
135 s, checked by `tests/unit/test_speech_timeouts_contract.py`. A client
that disconnects cancels its synthesis.

## Where `text_prep` lives

Inside the speech service, on every synthesis request, so the service reads
`MAX_SPOKEN_CHARS`. The spec lists `text_prep` under the bridge, but `bridge`
may not import `speech`, and shaping text for speech belongs with the engine
that speaks it.
