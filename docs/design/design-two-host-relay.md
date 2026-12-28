# The two-host relay: what runs where, and how a turn travels

Two roles: a **relay host** (a small always-on machine, no GPU) and a **GPU
host** (CUDA, enough VRAM for Whisper and Qwen together). The roles are
defined in `docs/design/design-host-role-names.md`; the arrangement was built
by `docs/plans/completed/plan-remote-speech.md`.

This describes the two-host arrangement as it actually runs, and traces one
voice turn end to end. The single-host case (one machine in both roles) is the
same code with loopback URLs; `deploy/GPU-HOST-SETUP.md` covers it.

## The thing worth getting straight first

**The chat model is not on the GPU host.** Only the *speech* models are.

The relay host runs its own OpenClaw agent, and that agent reaches whatever
model backend it is configured with — a cloud call out of the relay host, not
a call to the GPU host. What crosses the tailnet is **audio in, audio out**:
Whisper for transcription, Qwen for synthesis, both needing the GPU the relay
host does not have.

So there are two independent round trips in one turn, to two different places:

| Leg | Destination | Why there |
| --- | --- | --- |
| Audio → text, text → audio | the GPU host, over the tailnet | the GPU, and the `.gpu.lock` that serialises it |
| Text → agent → text | the relay host's own gateway, on loopback | the agent's session, workspace, files and tools are the relay host's |

Calling the GPU host "the model" is the one mental model that will mislead you
later: it holds no conversation state and knows nothing about the turn beyond
the bytes of one utterance.

## Topology

```mermaid
flowchart TB
    Browser["phone or laptop browser"]

    subgraph Relay["relay host"]
        Serve443["tailscale serve :443"]
        Bridge["bridge :8080<br/>Docker, host networking"]
        TSM["turn state machine"]
        SpeechClient["speech_client"]
        GatewayClient["gateway_client"]
        FileTree["file_tree (~/repos, ro)"]
        FilesTab["Files tab"]
        Gateway["OpenClaw gateway<br/>loopback"]
        Serve443 --> Bridge
        Bridge --> TSM
        Bridge --> FileTree
        TSM --> SpeechClient
        TSM --> GatewayClient
        FileTree --> FilesTab
        GatewayClient -->|"ws://127.0.0.1:18789"| Gateway
    end

    Cloud["cloud model"]

    subgraph Gpu["GPU host"]
        Serve8443["tailscale serve :8443"]
        Speech["speech service<br/>127.0.0.1:8090"]
        Worker["resident worker holding .gpu.lock<br/>Whisper (STT) · Qwen (TTS)"]
        Serve8443 --> Speech
        Speech --> Worker
    end

    Browser -->|"HTTPS + WSS, tailnet only<br/>tailscale serve, never funnel"| Serve443
    Gateway --> Cloud
    SpeechClient -->|"HTTPS :8443, bearer token<br/>X-Jarvis-Client: relay"| Serve8443
```

Everything on the GPU host binds loopback. `tailscale serve` on **8443** is the
only way in, chosen so a bridge keeps 443 on its own host. The GPU host also
runs its own bridge on its own 443; the two bridges are peers, each with its
own agent, sharing one speech service.

## One turn, step by step

What the relay host holds, and where each piece sends its bytes. Module names
are `src/onprem_jarvis/bridge/`.

1. **Record.** The browser captures Opus (`audio/webm;codecs=opus`, or
   `audio/mp4` on iOS) and sends `audio.chunk` frames over the WebSocket.
   `audio_buffer` reassembles them **by `seq`, never by arrival**, and the
   recording is complete only when the final chunk and every seq before it
   have landed. Cap: 25 MiB, which is many minutes of Opus.

2. **Transcribe — first trip to the GPU host.** `speech_client` POSTs
   `multipart/form-data` to
   `https://gpu-host.<tailnet>.ts.net:8443/v1/audio/transcriptions`, with the
   browser's MIME type preserved on the part (relabelling it breaks
   detection), carrying `Authorization: Bearer <token>` and
   `X-Jarvis-Client: relay`. Timeout **75 s** — deliberately longer than the
   GPU host's own worst case of 30 s queue wait + 30 s transcribe, so its
   error arrives before the caller gives up. The reply is `{"text": …}`.

   On the GPU host the request queues for `.gpu.lock`, which the resident
   worker holds for its whole life; the `X-Jarvis-Client` header is what lets
   its log say *whose* turn waited on the GPU
   (`"event":"speech.request.served","client":"relay"`).

3. **Think — the loopback trip, not a trip to the GPU host.** `gateway_client`
   calls `chat.send {sessionKey, message, idempotencyKey}` over
   `ws://127.0.0.1:18789` against the host's own gateway, on the dedicated voice
   session `agent:main:voice` — separate from Telegram so voice and chat do not
   share a context window. `runId` in the events is the `idempotencyKey`.
   Because `chat.send` has no system-prompt field, the brief is **prefixed to
   the message text** (`brief.py`, `design-bridge-brief-prompt.md`). Tool and
   progress events stream back and drive the working state the page shows.

4. **Deliver the text before speaking it.** `reply.final` is always sent to
   the browser **before** synthesis starts. The text is the authoritative
   answer, so a TTS failure still delivers it — a rule enforced by the turn
   state machine, not by the caller remembering.

5. **Synthesise — second trip to the GPU host, streamed.** `speech_client` opens
   `POST /v1/audio/speech/segments` and reads a length-prefixed stream:

   ```
   | uint32 BE text length | UTF-8 text | uint32 BE audio length | Ogg/Opus | … | 0x00000000 |
   ```

   One record per synthesis unit (roughly a sentence), each a complete
   Ogg/Opus file plus the text as shaped for speech, which the page uses for
   live captions. **The first segment plays while the rest render**, so time
   to first audio is one sentence's render rather than the whole reply's.
   A zero text length ends a healthy stream; a stream that stops without that
   end record is a failure, and the reader keeps what it already has.
   Timeout **135 s** (the GPU host's 30 s wait + 90 s render, plus headroom).
   A backend without the route answers 404 and the client falls back to
   `/v1/audio/speech` as a single segment.

6. **Play.** Audio goes to the browser as binary frames in 32 KiB chunks —
   small enough to keep the socket responsive, few enough not to thrash it.
   Every frame leaves through `channel.py`, the one place the redaction gate
   runs, so no caller can forget it.

**Abandoning a turn.** A new turn aborts the in-flight one: the bridge sends
`chat.abort` to the gateway and closes the segment stream, which cancels the
rest of the synthesis on the GPU host and frees the GPU. This is why the speech
service's token gate is **plain ASGI middleware and not Starlette's
`BaseHTTPMiddleware`** — the latter buffers the response body and breaks
`Request.is_disconnected`, which is the only signal that the listener left.
A test drives `http.disconnect` through the gate to keep that true.

## What crosses the tailnet, and what never does

| Crosses | Never crosses |
| --- | --- |
| One utterance's audio, relay host → GPU host | Either host's gateway token |
| The reply's text and its rendered audio | The agent's conversation or session state |
| `X-Jarvis-Client: relay`, for log attribution | The Files tab's contents — only names are listed |
| The shared speech bearer token | Anything to the public internet; `serve`, never `funnel` |

The Files tab deserves a note: each `FILES_ROOT_*` folder is mounted into the
bridge container **read-only at the same path**, so the path the page shows is
the path that host's own agent opens. Each bridge lists its own host's
folders. There is no shared filesystem, and that is deliberate — each bridge
is a window onto its own machine.

## Security, in layers

Independent ones, each useful if another fails:

1. **Tailnet membership.** Nothing is published to the LAN or the internet.
2. **A tailnet ACL** restricting 8443 to known machines — optional while every
   device on the tailnet is yours (the default policy plus the token suffices);
   add it before sharing the tailnet.
3. **A shared bearer token** on every speech request, checked with
   `hmac.compare_digest`. `/health` stays open so liveness works without the
   secret; everything else answers 401. A service started without a token
   logs `speech.auth.disabled` at startup rather than failing quietly open.
4. **`BRIDGE_ALLOWED_USERS`.** `tailscale serve` injects the viewer's login as
   `Tailscale-User-Login` and **replaces any client-supplied value**, so the
   bridge can trust it; anyone else on the tailnet is refused at `/ws`.

Note that the token gate covers **loopback too**. Once speech requires a
token, the GPU host's own bridge needs it as well — the whole point is that
there is no privileged path.

## Secrets: who holds which

| Secret | Lives on | Shared? |
| --- | --- | --- |
| `OPENCLAW_GATEWAY_TOKEN` | each machine, its own | never leaves it |
| `SPEECH_API_TOKEN` | the GPU host's speech + every calling bridge | one value, all of them |
| `OPENCLAW_SESSION_KEY` | each machine, its own | not secret, but per-machine |

## Failure modes and what you see

| Symptom | Cause |
| --- | --- |
| `bridge.startup.failed`, "gateway token mismatch", restart loop | wrong `OPENCLAW_GATEWAY_TOKEN`. Note `openclaw config get` **masks** secrets — reading it that way writes a mask |
| 401 on every turn; `/health` fine | `SPEECH_API_TOKEN` missing or wrong |
| `speech.auth.disabled` in the GPU host's journal | speech is exposed with no token at all |
| 503 `gpu_busy` | the other bridge's turn holds `.gpu.lock` past the wait |
| Text appears, no audio | TTS failed; by design the text still arrives |
| Audio stops mid-reply | segment stream ended without its end record |
| Files tab stuck on a stale snapshot; no `bridge.files.changed` | the watcher died; look for `bridge.files.watch.failed` |
| Exit code 2, `bridge.config.invalid` | bad `.env`; 1 means the gateway refused at startup |

## Latency shape

Two GPU round trips over the tailnet per turn, serialised by `.gpu.lock`
against the other bridge's turns. The tailnet hop itself is negligible next to
render time; what matters is that segment streaming moves first-audio from
*whole reply* to *first sentence*. Measurements live in
`docs/onprem-jarvis/findings-turn-latency.md`.

## Bringing it up

`deploy/RELAY-HOST-SETUP.md` is the runbook; `bash scripts/relay-bridge-up.sh`
does the whole sequence and is safe to re-run.

## Related

- `ARCHITECTURE.md` — module layout and the import rules
- `docs/design/design-speech-http-api.md` — the speech contract in full
- `docs/design/design-bridge-gateway-protocol.md` — the gateway frames
- `docs/design/design-speech-gpu-lock.md` — how the GPU is shared
- `docs/design/design-host-role-names.md` — what the host roles mean
- `deploy/RELAY-HOST-SETUP.md`, `deploy/speech/RUNBOOK.md` — the runbooks
