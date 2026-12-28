# onprem-jarvis v0.1 — Scope and Modules

Status: agreed scope, **built** (v0.1 done 2026-10-15; later work on top).
Supersedes the ordering in `epic-voice-relay.md` for v0.1 only; the epic
remains the long-range plan.

Date: 2026-10-12

## What changed after v0.1

Where this spec and the code disagree, the code and these documents win:

- **Speech runs resident, not cold.** Whisper and Qwen stay loaded in one
  supervised worker (`docs/design/design-speech-resident-worker.md`). Cold
  start is a fallback (`SPEECH_ENGINE=cold`).
- **`text_prep` lives in the speech service**, not the bridge
  (`docs/design/design-speech-http-api.md`).
- **Sentence-streamed playback shipped** (protocol v3), then smaller bounded
  units (`docs/design/design-speech-synthesis-units.md`).
- **The wire protocol is at v12.** The contract is
  `docs/design/design-client-protocol.md`; the old table here is gone. Do not
  copy the number into a third place: `tests/unit/test_doc_versions.py` holds
  this line and three others to `PROTOCOL_VERSION`.
- **The agent is a backend:** OpenClaw is one adapter behind
  `AGENT_BACKEND` (`openclaw`, `openai`, `echo`).
- **Speech is a client choice too**, since 2026-11-04: `SPEECH_CLIENT` picks
  `jarvis` (this project's own service, the default), `openai` (any
  OpenAI-compatible speech server) or `none` (a text-only client).
  `docs/design/design-speech-client-modes.md` and
  `guide-openai-compatible.md` §6.
- **A second bridge runs on a relay host** against its own agent, with speech
  on the GPU host (`docs/design/design-two-host-relay.md`). Speech and the GPU
  stay on the GPU host.
- **Not built:** slice 1b (containerized speech), and the relay.

## What v0.1 is

One thin vertical slice: **tap to talk, hear the agent answer.**

```mermaid
flowchart LR
    Tap["tap mic"] --> Speak["speak"] --> Send["tap send"] --> Transcript["transcript appears"]
    Transcript --> Working["working indicator"] --> Reply["agent reply arrives"] --> Spoken["reply is spoken"]
```

v0.1 exists to prove the voice loop end to end against the real Whisper and
Qwen models and a real OpenClaw agent.

## What v0.1 is explicitly not

| Deferred | Why | Since |
| --- | --- | --- |
| Public relay, VPS, domain, Caddy, certificates | Tailscale already provides authenticated remote access with real HTTPS. The relay is for *other people* | Still deferred; `plan-open-source.md` assumes Tailscale |
| Browser passphrase, rate limiting, shared secret | The tailnet is the authentication boundary | With the relay |
| Nested tool-call viewer | Needs the activity stream designed properly | Not built; one coarse status label |
| Hands-free / open mic / VAD / barge-in / wake word | v0.1 is tap-to-talk | Tap-to-interrupt only |
| PWA, push notifications, background audio | Needed for hands-free and a locked screen | Not built |
| Agent-initiated messages | The protocol must allow it; v0.1 does not use it | Not built |
| Obsidian / file context / skill lookup | The long-range product | Context tray (skills, files) and the Obsidian plug-in |
| Partial transcripts, true streaming STT | Turn-based is sufficient for tap-to-talk | Not built |
| Sentence-streamed TTS playback | The top latency win, kept out of the thin slice | Shipped 2026-10-16 |
| Mock speech backend | Testing happens on the GPU host | `deploy/bridge/stub_speech.py` |

## Topology

```mermaid
flowchart LR
    subgraph Clients["Laptop and phone"]
        B["Browser<br/>https://gpu-host.&lt;tailnet&gt;.ts.net"]
    end
    subgraph GpuHost["GPU host"]
        BR["Bridge<br/>serves UI, orchestrates turn"]
        G["OpenClaw Gateway<br/>127.0.0.1:18789"]
        SP["Speech service<br/>Whisper + Qwen"]
    end
    B <-->|"HTTPS + WebSocket<br/>via tailscale serve"| BR
    BR <-->|loopback| G
    BR <-->|loopback| SP
```

v0.1 ran everything server-side on the GPU host; clients reach it over the
tailnet. Development and testing happen on the laptop and the GPU host. Code
is written on the relay host, which since 2026-10-17 also runs a bridge for
its own agent (see "What changed").

### Secure context via Tailscale, not certificates

`getUserMedia` requires a secure context, so plain `http://192.168.x.x`
refuses the microphone with no useful error. One command on the GPU host
solves it:

```bash
tailscale serve --bg 8080
```

That terminates HTTPS with a real certificate for `gpu-host.<tailnet>.ts.net`
and proxies to the bridge's loopback port. The bridge never handles TLS.

- HTTPS certificates and MagicDNS must be enabled once in the tailnet admin
  console.
- Clients need Tailscale connected. It works over cellular, but it is a
  dependency other people may not accept.
- Use `serve` (tailnet-private), never `funnel` (public).
- The OpenClaw gateway stays loopback-only.

## Language and delivery

Python for both services; the browser page is plain HTML and JavaScript with
no build step. Code is authored on the relay host, pushed to the project's
repository, and pulled on the GPU host.

Bridge and web ship as Docker Compose. The speech service runs as a host
process under a systemd user unit, against the proven `~/voice_models`
environment (FP32 for Turing, pinned torch and `qwen-tts`, local checkpoints,
the GPU lock). Containerizing it (slice 1b) was planned and not built.

## Reference implementation

`reference/voice_models/` holds the proven speech scripts, byte-identical to
what runs on the GPU host and checksummed by `SHA256SUMS`, with a README
beside them. Models and the virtualenv are not included.

| What | Path | Host |
| --- | --- | --- |
| Live speech install (source of truth) | `~/voice_models/` | GPU host |
| Python environment for the scripts | `~/voice_models/.venv/` | GPU host |
| Whisper checkpoint | `~/voice_models/models/whisper-large-v3-turbo/` | GPU host |
| Qwen TTS checkpoint | `~/voice_models/models/Qwen3-TTS-12Hz-0.6B-CustomVoice/` | GPU host |
| **Shared GPU lock** | `~/voice_models/.gpu.lock` | GPU host |
| OpenClaw gateway | `127.0.0.1:18789` | GPU host |
| Vendored copy of the scripts | `reference/voice_models/` | this repo |

Run the scripts with that environment's interpreter, from that directory, so
the lock resolves correctly:

```bash
cd ~/voice_models
.venv/bin/python transcribe_opus.py <audio> --plain
.venv/bin/python tts_to_opus.py "text" --output artifacts/out.ogg
```

## Measured on the GPU host

Slice 0, 2026-10-12. Each command run twice; runs matched within ~40 ms. The
card was idle at baseline (OpenClaw holds no GPU memory).

| | model_load | inference | audio out | peak VRAM |
| --- | --- | --- | --- | --- |
| Whisper (STT) | 0.65 s | 0.67 s | — | 1.71 GiB |
| Qwen (TTS) | 1.50 s | 4.25 s | 2.96 s | 4.14 GiB |

TTS generation, through 38 and 296 characters: **1.33 s fixed + 0.0773 s per
character**, about 1.14× real time asymptotically. (That rate was superseded
on 2026-10-15 by the predictor CUDA graph, which renders 0.62 s per second of
audio. The measurement above stands as what v0.1 was decided from;
`deploy/speech/RUNBOOK.md` §3 holds the figure to hold a deployment to.) Qwen's peak VRAM grows with
output length (4.83 GiB at 296 characters).

v0.1 shipped cold start, since model loading (~2.15 s) was not the
bottleneck. That was reversed on 2026-10-15: per-request interpreter start-up
added ~5 s the in-script timings had missed
(`docs/plans/completed/plan-speech-warm-worker.md`).

Two levers came out of this measurement, and both stand:

1. **Make the agent terse rather than truncating it.** The brief prompt asks
   for one to three short sentences (`VOICE_BRIEF_PROMPT`,
   `docs/design/design-bridge-brief-prompt.md`).
2. **`MAX_SPOKEN_CHARS` as a backstop**: 200 at first, 400 since the
   predictor CUDA graph.

### Environment notes

- **flash-attn is not installed, on purpose.** FlashAttention-2 needs Ampere
  or newer; the RTX 2060 SUPER is Turing (SM75).
- **`sox` is missing**, so `qwen-tts` prints a SoX banner. Harmless: the
  script encodes through PyAV.
- **Qwen is FP32 only** on this GPU. FP16 sampling gave invalid
  probabilities and CUDA asserts; BF16 is unsupported on Turing.
- **OpenClaw: no upgrade without a reason.** The GPU host's 2026.8.2 has every
  primitive the bridge uses; the relay host runs 2026.9.4. (By 2026-11-24 the
  GPU host was on 2026.10.4, and `scripts/gateway-probe.py` passed on it.) Upgrade both hosts
  together. The bridge checks capabilities from `hello-ok`, not from a
  version number. Gateway details: `docs/design/design-bridge-gateway-protocol.md`.

## Modules

`ARCHITECTURE.md` is authoritative for layout and imports; `AGENTS.md` for
how code is written.

### `src/onprem_jarvis/speech` — speech service

An HTTP boundary over the validated models. The only module that touches the
GPU, through its worker. Contract: `docs/design/design-speech-http-api.md`.

```text
POST /v1/audio/transcriptions   multipart audio -> {"text": ...}
POST /v1/audio/speech           {"text"|"input","voice"} -> audio/ogg
POST /v1/audio/speech/segments  same body -> length-prefixed text + Ogg records
GET  /health                    process is up
GET  /ready                     every asset the scripts need is present;
                                resident also checks the worker is running
                                with both models loaded
```

- Whisper large-v3-turbo, FP16, PyAV to mono 16 kHz float.
- Qwen3-TTS, **FP32, sampling and subtalker sampling disabled** (a hardware
  constraint). Mono 48 kHz Ogg/Opus, ~32 kbps.
- **The GPU lock is `~/voice_models/.gpu.lock`, never a new one.** The
  reference scripts resolve `.gpu.lock` relative to their own directory, so a
  second lock file silently stops serializing against Telegram speech jobs.
  On an 8 GB card that is an out-of-memory error, not a slowdown.
- **Reuse `split_synthesis_units()` from `render_longform_opus.py`
  verbatim**: 220-char units, sentence split with a comma fallback, a token
  ceiling of `min(1024, max(192, len(unit) * 2))`, 0.12 s pauses. Those
  constants fix Qwen's runaway repetition and were found empirically. This is
  the rule for the cold engine. The default resident worker plans whole
  sentences instead and keeps the token ceiling and the pauses; both policies
  are in `docs/design/design-speech-synthesis-units.md`.
- Never logs audio or transcript text.

### `src/onprem_jarvis/bridge` — orchestrator and server

Serves the UI, holds the browser WebSocket, sequences a turn. The only code
that knows OpenClaw's API is the gateway adapter.

The turn state machine:

```mermaid
stateDiagram-v2
    [*] --> idle
    idle --> receiving_audio
    receiving_audio --> transcribing
    transcribing --> agent_running
    agent_running --> synthesizing
    synthesizing --> idle
```

Rules: one turn at a time, and a new turn aborts the in-flight one; STT
failure returns to idle with a retryable error; **TTS failure still delivers
the final text**, since the text is the authoritative answer; abort
propagates to the agent. **A turn is the bridge's, not the connection's**
(v9): a page that leaves mid-turn leaves the agent working; only a recording
it was still sending is dropped.

The gateway connection uses the shared token under OpenClaw's
trusted-local-backend exception (loopback, `client.mode: "backend"`), which
skips device pairing. Switch to an own revocable device token before the
bridge is reachable from outside its host (`docs/tech-debt.md`).

### `web` — browser client

Plain HTML/JS, served by the bridge; no framework, no build step. The shared
client core is `web/core/` (`web/core/README.md`); the page is its first
shell (`web/README.md`).

## Configuration

Each service reads one `.env`; the examples document every variable:
`.env.example` at the repository root for the bridge, and
`deploy/speech/speech.env.example` for the speech service.
The v0.1 core:

| Variable | Service | Purpose |
| --- | --- | --- |
| `BRIDGE_PORT` | bridge | Loopback port; `tailscale serve` fronts it |
| `BRIDGE_ALLOWED_USERS` | bridge | Tailnet logins allowed to use `/ws` (required) |
| `OPENCLAW_GATEWAY_URL`, `OPENCLAW_GATEWAY_TOKEN` | bridge | The gateway; the token needs `operator.read` + `operator.write` |
| `OPENCLAW_SESSION_KEY` | bridge | The dedicated voice session. End session moves to `<key>-<UTC stamp>` |
| `STT_URL`, `TTS_URL`, `TTS_VOICE` | bridge | Speech endpoints and voice (`Aiden`; `Ryan` available) |
| `VOICE_BRIEF_PROMPT` | bridge | Keeps spoken replies to 1-3 short sentences; prefixed to the message for OpenClaw |
| `MAX_SPOKEN_CHARS` | speech | Spoken-reply cap after `text_prep`; default 400 |

Later additions: `AGENT_BACKEND` and `OPENAI_*`, `SPEECH_CLIENT` and
`SPEECH_OPENAI_*`, `BRIDGE_NAME`, `BRIDGE_FILE_ROOTS`, `BRIDGE_VAULT_ROOT`,
`BRIDGE_ATTACHMENT_ROOT`, `BRIDGE_ALLOWED_ORIGINS`, `BRIDGE_STATE_DIR`,
`LOG_FILE`, `SPEECH_API_TOKEN`, `SPEECH_CLIENT_NAME`, `SPEECH_ENGINE`.

## Build order

| # | Slice | Exit test | State |
| --- | --- | --- | --- |
| 0 | Measure cold-start latency on the GPU host | Cold vs warm decided | Done |
| 1 | Speech service on the host, both engines, GPU lock, systemd unit + runbook | curl in, correct text and playable audio out | Done |
| 1b | Containerize the speech service | Same contract test against the container | Not built |
| 2 | Bridge gateway client against the GPU host's OpenClaw | A scripted prompt returns a streamed reply | Done |
| 3 | Bridge server + web, **text turn only** | Type a message in the laptop browser, see the reply | Done |
| 4 | `speech_client` + TTS playback | Typed message, spoken reply | Done |
| 5 | Web mic + turn audio path | **Tap-to-talk voice conversation end to end** | Done |
| 5b | Same URL on the phone | iOS capture format and Ogg playback | Done (`usertest-iphone-1.md`) |
| 6 | Failure behavior and status polish | TTS down still yields text; STT failure retries cleanly | In the turn rules and tests; no separate sign-off recorded |
| 7 | *(post-v0.1)* Sentence-streamed TTS playback | First audio under ~11 s on a 300-char reply | Done 2026-10-16 |

## Decisions made

| Decision | Choice |
| --- | --- |
| v0.1 interaction | Tap to talk, tap to send. Not hands-free |
| OpenClaw session | A dedicated voice session, not the Telegram one |
| Progress model (story 5) | **Rejected.** A second model narrating work is the wrong fix for an agent that misreports work. Show ground truth instead: real tool events |
| Language | Python services; plain JS browser. An official Node gateway client exists, but the loopback exception removes the hard part, so a Python client stays cheap |
| HTTPS / remote access | `tailscale serve`. No certificates in application code |
| Spoken reply length | Terse by instruction first, `MAX_SPOKEN_CHARS` as backstop |
| OpenClaw upgrade | Not without a reason; both hosts together |
| Gateway transport | The WebSocket protocol, not OpenClaw's `/v1/chat/completions`: that endpoint carries no tool or observer events |
| Speech service shape | Cold start in v0.1; **resident since 2026-10-15** |

## Known risks, as they turned out

- **iOS capture format:** iOS records `audio/mp4` (AAC). The bridge accepts
  whatever MIME the browser reports; PyAV decodes it.
- **Ogg/Opus on Apple browsers:** plays on iOS 26.6.2 once started from a tap.
- **Autoplay:** a tap to send is not recent enough for a reply that arrives
  seconds later. The client unlocks one reusable audio element inside the tap
  and plays every reply through it (`web/README.md` note 9).
- **Turn latency** was dominated by TTS: see `findings-turn-latency.md`.

## Open for later

- How the agent reaches you when work finishes after you walked away: speak
  unprompted, queue silently, or a real push.
