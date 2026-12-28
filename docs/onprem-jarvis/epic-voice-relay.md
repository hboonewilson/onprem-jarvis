# OpenClaw Voice Relay: Epic and Technical Overview

Oct 10, 2026. Reconciled Oct 13, 2026 against `spec-v0-1.md`, which is authoritative for v0.1 and deliberately narrower than this epic. The story ordering here is the long-range plan, not the build order.

**Status, 2026-12-01** (was 2026-10-23). What was built reaches the bridge over Tailscale, not through a relay. `plan-open-source.md` assumes users already have Tailscale and leaves the relay out of scope. Stories 3, 6 and 7 are done that way; stories 1, 2 and 4 wait on the relay; story 5 is a single coarse status label.

## Problem and goal

An OpenClaw user whose server sits on a home network, unexposed to the internet, can only talk to their agent through a third-party chat app such as Telegram. That app's servers sit in the middle of every message, and voice goes through them too.

The goal is a self-hosted replacement for that middleman: a browser page plus a small relay the user owns, so voice and text reach the agent without Telegram, without paid voice APIs, and without opening the home network.

The home server already runs OpenClaw with local speech-to-text (STT) and text-to-speech (TTS). This project does not replace those; it gives them a new front door.

## Epic

**As an** OpenClaw user whose server is not exposed to the internet, **I want** an open-source relay I host myself and a browser page that connects to it, **so that** I can have voice and text conversations with my agent from any device without Telegram, paid voice APIs, or opening my home network.

**Epic is done when**

- A new user can clone the repo and reach a working voice conversation in under 30 minutes with only a cheap VPS and their existing OpenClaw setup.
- The home server accepts no inbound connections; it holds one outbound connection to the relay.
- No audio or text passes through any third-party service.
- Everything ships as open-source containers that run on any VPS, not only AWS.

## Architecture

Three parts, two of them new. The relay is the only public piece; the bridge dials out to it, so the home network stays closed.

```mermaid
flowchart LR
    subgraph Device["Any device"]
        B["Browser page<br/>mic, speaker, chat view"]
    end

    subgraph VPS["User's VPS (public)"]
        R["Relay<br/>serves the page,<br/>pairs browser to bridge"]
    end

    subgraph Home["Home machine (not exposed)"]
        BR["Bridge<br/>OpenClaw channel"]
        G["OpenClaw gateway<br/>agent, memory, tools"]
        S["STT / TTS<br/>local models"]
    end

    B <-->|"HTTPS + WebSocket"| R
    BR -->|"outbound WebSocket,<br/>held open"| R
    BR <-->|"HTTP"| G
    BR <-->|"HTTP"| S
```

The browser and the bridge both connect **to** the relay; the relay never connects to the home machine. The bridge is the same shape as OpenClaw's Telegram channel, with the relay standing in for Telegram's servers.

## Feature stories

Stories are ordered to build a thin end-to-end path first (1 to 3), then harden it (4 to 5), then polish (6 to 7). Story 3 is the walking skeleton; nothing after it starts until it works.

### 1. Deploy the relay

*Not started.*

**Rescoped to pre-release.** `tailscale serve` already gives the author real HTTPS, so the relay's purpose is *distribution*: other people will not run a tailnet. Story 4 moves with it.

**As a** self-hoster, **I want** to run the relay as a single container on any VPS, **so that** I have a public address my browser and bridge can reach.

- Given a VPS with Docker and a domain pointed at it, when I run `docker compose up`, then the relay serves the page over HTTPS with an auto-issued certificate.
- Given no bridge is connected, when I open the page, then it says the home server is offline rather than failing silently.
- The relay reads all settings from environment variables; nothing is hardcoded.

### 2. Connect the bridge

*Not started (the bridge serves the page itself, behind `tailscale serve`).*

**As a** self-hoster, **I want** the bridge to run next to OpenClaw and dial out to my relay, **so that** my home network stays closed.

- Given a relay URL and shared secret, when the bridge starts, then it connects outbound and the relay shows it as online.
- Given the connection drops, when the network returns, then the bridge reconnects on its own within 30 seconds.
- Given the bridge is running, then no port on the home machine is reachable from the internet.
- The bridge rejects a start with a missing or default secret.

### 3. Talk to the agent (walking skeleton)

*Done over the tailnet (v0.1).*

**As a** user, **I want** to speak a phrase on the page and hear my agent reply, **so that** the whole loop is proven without Telegram.

- Given the relay and bridge are up, when I hold the mic button and say a short phrase, then my transcript appears, the agent's text reply appears, and the reply plays as audio.
- Given the same agent on Telegram, when I ask it to recall something from that chat, then it does: same memory, same tools, same persona.
- Audio quality and latency are not graded here; the loop only has to complete.

### 4. Secure browser access

*Covered by the tailnet for now: `/ws` admits only logins in `BRIDGE_ALLOWED_USERS`.*

**As a** self-hoster, **I want** only me to be able to use my relay, **so that** a stranger with the link cannot talk to my agent or run its tools.

- Given a fresh browser, when I open the page, then I must enter a passphrase before the mic or chat is enabled.
- Given five wrong attempts, then the relay rate-limits that client.
- The browser never holds the relay-to-bridge secret, the gateway token, or any provider key.

### 5. Provide fast progress updates while the agent works

*Partly: one coarse status label ("Using tools…"). The tool-call viewer is not built.*

**As a** user, **I want** quick, useful updates while the primary agent is thinking or running tools, **so that** I know what it is doing even when the final answer takes time.

**Revised: no progress model.** The complaint is an agent that sometimes reports work it has not done; a second model narrating would manufacture exactly that kind of unverifiable claim. The Gateway already emits ground truth (`session.tool` and operation lifecycle events, `session.observer` digests). What is wanted is a drill-down view of tool calls as they happen, expandable and nestable.

Because the underlying tools may be raw CLI or bash, the bridge still needs a redaction gate between tool events and the browser. It classifies each command, removes secrets and sensitive arguments, and emits a structured event such as `command_started(action="run tests")` or `command_finished(action="run tests", result_summary="passed")`. Showing the literal command is an explicit, user-configurable transparency policy—not the default.

- Given a voice or text request, when the bridge accepts it, then the page immediately shows an in-progress state.
- Given the primary agent starts, updates, or completes a command or tool call, then the UI can show a concise, user-safe action update or activity graphic, similar to Telegram.
- Given the primary agent is still working, then the UI shows the latest Gateway status digest without interrupting or replacing the agent's eventual response.
- Given the primary agent produces the final response, then progress updates stop and the final text/audio is presented as the authoritative answer.
- Progress updates must not expose secrets, hidden prompts, sensitive tool arguments, or unsupported claims about work that has not occurred.
- Raw CLI/bash text is never shown by default; any displayed command must pass redaction and an explicit allowlist/policy first.
- If activity events are unavailable or fail, the request continues normally with a basic in-progress indicator.

### 6. Text fallback

*Done.*

**As a** user, **I want** to type instead of speak, **so that** I can use the page where I cannot talk.

- Given the page is open, when I type a message and send it, then the reply appears as text and, optionally, plays as audio.
- A toggle mutes audio replies without disconnecting.

### 7. Pluggable speech backends

*Done 2026-11-04 (open-source slice 3). The speech service takes OpenAI's request shape, and `SPEECH_CLIENT` picks `jarvis`, `openai` or `none`. Both acceptance criteria hold: Speaches is reached by setting `SPEECH_OPENAI_BASE_URL` with no code change, and the root `README.md` names the tested backends. Only the relay-side stories are left.*

**As a** self-hoster, **I want** to point the bridge at any OpenAI-compatible STT and TTS endpoint, **so that** the project is not tied to one set of models.

- Given a Speaches instance or similar, when I set its URL in the bridge config, then transcription and synthesis use it with no code change.
- The README lists at least two tested backends.

## Technical overview

### Components

| Component | Runs on | Role | Ships as |
| --- | --- | --- | --- |
| Frontend | Browser | Mic capture, audio playback, transcript and chat view, passphrase screen | Static files served by the relay |
| Relay | User's VPS | Serves the frontend, terminates HTTPS, authenticates the browser and the bridge, forwards messages between them | One container, plus Caddy for certificates |
| Bridge | Home machine | Holds the outbound connection to the relay, calls STT, the OpenClaw gateway and TTS, streams replies back | One container, or an OpenClaw channel plugin |

The relay holds no state beyond live connections. It stores no audio, no transcripts, and no history; the agent's memory lives in OpenClaw as it does today.

### Message flow

One voice turn, from the user pressing the mic to hearing the reply:

```mermaid
sequenceDiagram
    participant B as Browser
    participant R as Relay
    participant BR as Bridge
    participant S as STT / TTS
    participant G as OpenClaw

    B->>R: audio chunks (WebSocket)
    R->>BR: forward on the held connection
    BR->>S: transcribe
    S-->>BR: text
    BR-->>R: transcript
    R-->>B: show transcript
    BR->>G: chat request
    G-->>BR: streamed reply text
    BR->>S: synthesize, sentence by sentence
    S-->>BR: audio
    BR-->>R: reply text + audio chunks
    R-->>B: show text, play audio
```

Text turns skip the first STT call and otherwise follow the same path. A single message type with a `type` field (`audio`, `text`, `transcript`, `reply_chunk`, `audio_chunk`, `status`) keeps the relay dumb: it forwards without inspecting content.

### Why outbound-only works

Home routers block incoming connections but allow outgoing ones. The bridge opens a WebSocket **to** the relay and keeps it open with heartbeats, the same way OpenClaw already reaches Telegram's servers. The relay then has a live channel back to the home machine without the home machine ever listening on a public port. Cloudflare Tunnel and ngrok use the same trick; this project owns the relay instead of renting it.

### Relay setup, sketched

- Each side reads one `.env`; a setup script generates the bridge-to-relay
  secret (`RELAY_SECRET`) and the browser passphrase. The bridge also needs
  `RELAY_URL`, the gateway URL and token, and `STT_URL`/`TTS_URL`.
- One hostname, one A record. Caddy routes by path and issues the
  certificate: `/` the static page, `/ws` the browser (session token after the
  passphrase), `/bridge` the bridge (`RELAY_SECRET`). Same origin for page and
  socket means one certificate and no CORS.
- Without a domain: a free dynamic DNS name (e.g. DuckDNS), or `sslip.io` for
  testing.
- Any $5/month VPS with Docker and a public IPv4 is enough; check that the
  provider's firewall opens 443.

### Security

- Two trust boundaries: browser to relay (passphrase, rate-limited) and bridge to relay (shared secret). A browser that passes the first still cannot reach the gateway directly.
- Secrets stay on the home machine. The browser holds a session token only.
- The relay is single-tenant by design: one relay, one bridge, one owner. Multi-user support would need per-user sessions and is out of scope.
- The relay sees audio and text in transit. Because the user runs it, that is acceptable for version 1; end-to-end encryption between browser and bridge is a possible later story.

### Reuse

- The browser side can start from [openclaw-voice](https://github.com/Purple-Horizons/openclaw-voice) (MIT), which already does mic capture, Whisper STT, sentence-streamed TTS and a gateway integration, but assumes the voice server is reachable directly. The relay-and-bridge split is the new part.
- STT and TTS stay external: [Speaches](https://github.com/speaches-ai/speaches) or any OpenAI-compatible server.
- The bridge should follow OpenClaw's third-party channel plugin shape so it appears beside Telegram in the user's config.

## Out of scope and open questions

**Not in this epic**

- Building or improving STT and TTS models; the bridge calls whatever the user runs.
- Multi-user relays, accounts, or a hosted service.
- Native mobile apps; the browser page is the client.
- Wake-word or always-listening modes.

**Open questions, resolved**

- [x] *Does the plugin API expose streaming replies?* Moot. The bridge is a standalone service talking to the Gateway directly, where streamed deltas, tool events and observer digests all exist — source-confirmed against the reference deployment's 2026.8.2. Plugin packaging stays an installation question for later.
- [x] *Should STT run in the browser?* No. It would tie the project to browser speech APIs and send audio to a browser vendor, defeating the point. Whisper runs on the GPU host, measured at 0.65 s load and 0.67 s transcription.
- [x] *Which two speech backends for story 7?* **Answered 2026-11-04** by slice 3. They are this project's own Whisper + Qwen service (`SPEECH_CLIENT=jarvis`) and Speaches (`SPEECH_CLIENT=openai`), the second run on CPU in the `local` compose profile. Any other OpenAI-compatible speech server is the same setting.
- [x] *License?* MIT when it goes public, matching openclaw-voice and Speaches; `LICENSE` is MIT. **The rename ran on 2026-11-04** (`plan-open-source.md`, decision 3): the project, distribution and import package are `onprem-jarvis` / `onprem_jarvis`. The wire headers, the `SPEECH_CLIENT=jarvis` value, the `JARVIS_*` environment variables and the assistant's own name deliberately stayed, which is why "Jarvis" still appears in these documents.

**Still open**

- [ ] How the agent reaches the user when work finishes after they have walked away: speak unprompted, queue silently, or a real push notification. The protocol envelope already permits agent-initiated messages; nothing uses them yet.
- [ ] Whether the relay or a VPN mesh is the better remote-access answer for the author personally. A VPN reaches the bridge from anywhere with no relay code at all; the relay matters mainly for other people, who will not run a VPN mesh. *Answered for the first release only, 2026-11-04: `plan-open-source.md` ships on Tailscale and leaves the relay out of scope. The question stays open beyond it, because the relay is what removes the tailnet requirement for other people.*
