# onprem-jarvis

**Talk to your own agent, out loud, from anywhere — and have it work in your
Obsidian vault with you, in the same folders you already use.**

Your agent runs on your own machine. Today the only way to reach it from your
phone is a chat app someone else owns, so every message and every voice clip
crosses their servers, and you type instead of speak. This project is a front
door you own: a page on your phone or laptop, or a panel inside Obsidian, that
talks to a small bridge running beside your agent. No third-party chat app. No
paid voice API. No port opened on your home network.

Nothing in it is tied to one vendor. The agent, the speech models, the client
and the machines are all seams you can swap.

## What you can do

- **Speak, and hear the answer.** Press the button, talk, listen. Interrupt
  mid-sentence and it stops. Or type, and read the reply instead.
- **Work in your vault.** Ask about the note you have open, or about a passage
  you selected. Add notes and whole folders as context. The agent reads the
  same files you do, in the same folder structure — not a copy, not an upload.
- **Hand it a file.** Attach anything from the panel or the page. It goes with
  your next message and is deleted when you end the session.
- **Use a skill.** Your agent's skills are a list you pick from.
- **Come back later.** Sessions are kept, and you can reopen an old one.
- **Use your phone.** The same page and the same plug-in work on iOS, over
  your own network, with the reply spoken aloud.

## Nothing here is locked to a vendor

Every seam is one environment variable. Swap any part without touching code.

| Part | What you can run | How |
| --- | --- | --- |
| The agent | Ollama, llama.cpp, vLLM, LM Studio, OpenRouter, OpenAI — anything OpenAI-compatible. Or an OpenClaw agent | `AGENT_BACKEND` |
| Speech | This project's own Whisper + Qwen service on your GPU, Speaches on a CPU, any OpenAI-compatible speech server, or no speech at all | `SPEECH_CLIENT` |
| The client | The browser page, the Obsidian plug-in, or your own — both are thin shells on one shared core | `web/`, `clients/obsidian/` |
| The machines | Speech on one host, the bridge on another, joined over your network | `SPEECH_API_TOKEN` |
| Your files | Which folders the agent may read, and where attachments land | `ATTACHMENTS_ROOT` |

Your voice, your models, your notes and your conversation history stay on
hardware you own. The project stores no audio or transcript off your machines,
because there is nowhere else for it to go.

## Why Tailscale

Tailscale builds a private mesh network out of your own devices. Your phone on
mobile data, your laptop in a cafe and the machine at home all join one
network that only you can see. Nothing is published to the internet and no
router port is opened.

That is what makes this project small. One command, `tailscale serve`, gives
the page a real HTTPS certificate on your own private name — which is what a
browser demands before it will open a microphone — and it proves who you are
before the bridge ever sees the request. So there is no certificate handling
in the code, no reverse proxy, no DNS, no password screen and no account
anywhere.

**It is required, not optional.** There is no version of this that runs over
plain HTTP on a home LAN, and nothing but `tailscale serve` may front the
bridge: [`docs/design/design-bridge-trust-model.md`](docs/design/design-bridge-trust-model.md)
says why, and `SECURITY.md` states the boundary.

## Try it

A demo profile runs an echo agent and a stub speech service: no GPU, no model
download, no API key, no account. It exists to prove the hard parts — the
microphone, the socket, the streaming and the playback — before you choose
real models.

**[`docs/QUICKSTART.md`](docs/QUICKSTART.md) — ten minutes to a spoken
reply**, then your own models on your own machine. It is verified on Linux;
read its first section before you start on macOS or Windows.

The Obsidian plug-in has its own page:
[`clients/obsidian/README.md`](clients/obsidian/README.md).

## What runs where

The speech service runs where the GPU is. A bridge runs beside each agent and
serves the page. Clients reach it over your tailnet. `ARCHITECTURE.md` §1 has
the diagram.

| Path | Contents |
| --- | --- |
| `src/onprem_jarvis/` | The services: `speech`, `speech_worker`, `bridge` |
| `web/` | The browser client, and the shared client core in `web/core/` |
| `clients/obsidian/` | The Obsidian plug-in |
| `deploy/` | Dockerfile, Compose, systemd unit, runbooks |
| `reference/voice_models/` | The four frozen speech scripts the GPU worker imports at runtime, with verified checksums |
| `docs/` | Design decisions, plans, spec and findings |

## Read next

| Document | Purpose |
| --- | --- |
| `docs/QUICKSTART.md` | Set it up and reach a spoken reply |
| `docs/onprem-jarvis/epic-voice-relay.md` | What this is for, and where it is going |
| `docs/onprem-jarvis/spec-v0-1.md` | What was built, and why each decision went that way |
| `AGENTS.md` | How to develop in this repo, and a map of the rest of the docs |
| `ARCHITECTURE.md` | Runtime shape, where code goes, allowed imports, GPU rules |
| `CONTRIBUTING.md` | Setup, the checks CI runs, and how to send a change |
| `deploy/speech/GPU-INSTALL.md` | Build the GPU speech service from nothing |
| `SECURITY.md` | The threat model, and how to report a vulnerability |

## Where it stands

The voice loop, both clients, the swappable backends and the GPU speech
service are built and in daily use. Not built: hands-free or wake-word
listening, a drill-down view of the agent's tool calls, and the public relay
that would remove the Tailscale requirement for people who will not run a mesh
network (`docs/onprem-jarvis/epic-voice-relay.md`).

MIT licensed.
