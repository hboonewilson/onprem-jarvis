# onprem-jarvis

Self-hosted voice and text interface to an OpenClaw agent. Speak from a browser
or Obsidian, hear the agent reply, without a third-party chat app in the middle.

<!-- BEGIN: quickstart -->
## Quickstart: ten minutes to a spoken reply

You need **Docker** and **Tailscale**. Tailscale is not optional:
`tailscale serve` is what gives the page real HTTPS, and a browser will not
open a microphone over plain `http://` to another machine. There is no
certificate handling in this project because there is no need for any.

**This quickstart is verified on Linux, and does not work as written on
macOS or Windows.** Every service uses host networking, deliberately, and
`compose.yaml` says why. On Docker Desktop, "host" is the loopback of
Docker's own Linux VM rather than your machine's, so the bridge builds,
starts, reports `healthy`, logs that it is listening — and nothing on your
machine can reach it, `tailscale serve` included. Measured on macOS on
2026-12-10: every container healthy, `/healthz` answering inside the
container, and `curl http://127.0.0.1:8080/healthz` refused on the host.
Docker Desktop has an **Enable host networking** setting under Settings →
Resources → Network which may remove this; it is untested here, and turning
it on is a change to your whole Docker install, not to this project. Either
way, read `docs/onprem-jarvis/findings-stranger-test-2026-12-10.md` first:
stuck point 2 records a Compose override that worked, and the trust model it
had to preserve.

**Two things about Tailscale, before you start.** Both are one-time, both are
outside this repository, and both make the `tailscale serve` step below fail
in a way that does not mention them:

1. **Turn on HTTPS Certificates** (and MagicDNS) in the tailnet admin
   console, under DNS. Without it `tailscale serve` cannot get a certificate.
2. **On Linux, `tailscale serve` needs root.** Run `sudo tailscale set
   --operator=$USER` once, or prefix the serve command with `sudo`. Without
   either it prints a permission error and **still exits 0**, so it looks
   like it worked and `tailscale serve status` is simply empty.

The demo runs an **echo agent** and a **stub speech service**. No GPU, no
model download, no API key, no account anywhere. It exists to prove the hard
parts — microphone, WebSocket, streaming, playback — before you choose a real
agent and real voices.

**It does not transcribe what you say.** The stub returns one fixed sentence
for any audio you send it:

> This is the stub speech service.

So whatever you say, that is the transcript you will see, and that sentence
is what the echo agent says back. That is the demo working correctly.

**It does not speak the reply either.** The stub has no voice, so the audio
that comes back is a short two-note chime, not that sentence read aloud.
Hearing the chime is the point: it is the proof that recording, streaming
and playback all worked. Real transcription and a real voice both need a
real speech service, two sections down.

```bash
git clone https://github.com/<owner>/onprem-jarvis.git
cd onprem-jarvis
cp .env.example .env
$EDITOR .env                            # set BRIDGE_ALLOWED_USERS, see below
docker compose --profile demo up -d --build
tailscale serve --bg 8080
tailscale serve status                  # prints the https://… URL to open
```

Then open that URL on a phone or laptop **signed in to the same tailnet**,
press the microphone button and say something. You should see "This is the
stub speech service." on the page and hear a short chime — the stub's fixed
transcript and its fixed clip, as above. That one turn proves the
microphone, the WebSocket, the streaming and the playback.

`BRIDGE_ALLOWED_USERS` is the only value you must fill in. It is your tailnet
login, and `tailscale whois <your-device-ip>` prints it in full. Use that
command, not the owner column of `tailscale status`: on 2026-12-10 that
column printed the login cut off at the `@`, and a truncated login is
accepted into `.env` and then refuses every turn. Anyone on the tailnet
who is not in that list is refused at the WebSocket; the agent behind it has
shell tools, so being on the tailnet is deliberately not enough.

`BRIDGE_TRUST_PROXY=tailscale` is already set for you, and it is the reason
the `tailscale serve` line above is a step and not a suggestion. The bridge
decides who you are from a `Tailscale-User-Login` header, and a header is
worth exactly as much as whatever set it. `tailscale serve` authenticates the
viewer and overwrites any value the client sent, so it can be believed;
nothing else in front of the bridge can be, and with the variable unset the
bridge answers 403 to everything that needs an identity. **There is no
Tailscale-free demo.** Running the demo profile on a laptop with no tailnet
gets you a page that loads and then refuses every request: the static files
are served to anyone, but `/ws` and `/api/` answer 403 because no trusted
front end set the identity header, and a browser cannot set it. The
microphone is not the obstacle — `http://127.0.0.1:8080` is a secure context,
so the button works there (`web/README.md`). The identity header is.

### What each step costs

Measured on 2026-11-04 on a Raspberry Pi 5 (arm64, 8 GB), the slowest machine
this is tested on. A laptop or cloud VM is faster. The date matters: these are
one day's numbers on one machine, not a guarantee.

| Step | First run | Again |
| --- | --- | --- |
| `git clone` | 5-20 s | — |
| `cp` and edit `.env` | 1-2 min, mostly finding your tailnet login | — |
| `up --build`: pull `python:3.13-slim` (~45 MB compressed) | 20-60 s | cached, 0 s |
| `up --build`: build the image — install the pinned dependencies and copy the tree | 1 min 15 s, measured | cached, 0 s |
| `up --build`: start both containers and answer `/healthz` | 10-20 s | 10-20 s |
| `tailscale serve --bg 8080` | 5 s | — |
| Open the page, allow the microphone, one turn | 30 s | — |
| **Total** | **4-6 minutes** | under a minute |

The build figure is a real `docker build --no-cache` on a Pi 5, not an
estimate. Nothing in the demo downloads a model, so there is no
multi-gigabyte step hiding in that table; the dependency install is the long
pole, and it is the same wheels every time, pinned by hash in
`requirements/bridge.lock`. The honest risk to the ten minutes is not the
software: it is finding your tailnet login the first time.

`tests/integration/test_demo_profile.py` runs this path for real and times it
against a ten-minute budget. It needs a Docker daemon, so it is skipped
unless you ask for it. It also needs a Python environment, which the
quickstart above does not create — that path is Docker only.
`CONTRIBUTING.md` has the three lines that build one. Then:

```bash
JARVIS_DEMO_IT=1 .venv/bin/python -m pytest tests/integration -q
```

It drives one full voice turn through the same WebSocket the browser uses and
checks that a transcript, a reply and playable audio come back. The two things
it cannot check for you are the `tailscale serve` step and a real microphone
and speaker.

### Then: your own models, on your own machine

`--profile local` adds [Ollama](https://ollama.com) for the agent and
[Speaches](https://github.com/speaches-ai/speaches) for speech, both able to
run on a CPU. In `.env`:

```bash
AGENT_BACKEND=openai                                   # section 4
OPENAI_BASE_URL=http://127.0.0.1:11434/v1
OPENAI_MODEL=llama3.2:1b

SPEECH_CLIENT=openai                                   # section 5
SPEECH_OPENAI_BASE_URL=http://127.0.0.1:8000/v1
SPEECH_OPENAI_TTS_MODEL=speaches-ai/Kokoro-82M-v1.0-ONNX
SPEECH_OPENAI_STT_MODEL=Systran/faster-whisper-small
TTS_VOICE=af_heart                                     # a Kokoro voice, not Aiden
```

Speaches is not wired in by hand: it is an ordinary OpenAI-compatible speech
server, which is what `SPEECH_CLIENT=openai` is for. Then:

```bash
docker compose --profile local up -d --build
docker compose exec ollama ollama pull llama3.2:1b
docker compose restart bridge
```

Be honest with yourself about the time: these images are large and each
downloads a model on first use, so budget **20-40 minutes and several
gigabytes**, not ten minutes. A 1B model answers on a CPU in seconds; a 7B one
does not.

Two things to know before your first turn here. `TTS_VOICE` is one setting
shared by every speech mode, but voice names are not portable between
engines — `Aiden` is a voice the demo's stub and this project's own service
understand, `af_heart` is a Kokoro one — so it changes whenever
`SPEECH_CLIENT` does. And unlike the chat backend, **the speech client does
not check its model names at startup**: a wrong `SPEECH_OPENAI_TTS_MODEL`,
`SPEECH_OPENAI_STT_MODEL` or `TTS_VOICE` is a failed first turn, not a
refused start.

### Then: swap in anything

Every seam is an environment variable, documented in `.env.example`:

| Swap | How |
| --- | --- |
| The agent | `AGENT_BACKEND=openai` and any OpenAI-compatible server — llama.cpp, vLLM, LM Studio, OpenRouter, OpenAI. Or `openclaw` for an [OpenClaw](https://github.com/openclaw) agent on the same machine |
| Speech | `SPEECH_CLIENT=openai` and any OpenAI-compatible speech server — Speaches, or a hosted one. `jarvis` is this project's own service, `none` turns speech off and leaves a text client |
| The machines | Speech can live on one host and the bridge on another, reached over the tailnet with `SPEECH_API_TOKEN`. `deploy/RELAY-HOST-SETUP.md` is a worked example |
| The GPU | The CUDA Whisper + Qwen service is an optional backend, not a requirement. Build it with `deploy/speech/GPU-INSTALL.md`, then run it with `deploy/speech/RUNBOOK.md` |
| Attachments | `ATTACHMENTS_ROOT` points at a folder on the bridge's machine, and a paperclip appears in every client. Files you attach are copied there, read by the agent, and deleted when you end the session. Unset, no client offers to attach anything |

### If it does not come up

| Symptom | Likely cause |
| --- | --- |
| `bridge.config.invalid` in the logs | A variable is missing or malformed; the message names it. Fix that line in `.env` and `up -d` again |
| `tailscale serve` printed an error, or `tailscale serve status` is empty although you ran it | On Linux it needs root and still exits 0. `sudo tailscale serve --bg 8080`, or `sudo tailscale set --operator=$USER` once |
| `tailscale serve` cannot get a certificate | HTTPS Certificates is off in the tailnet admin console. Turn it on under DNS, with MagicDNS |
| The transcript is not what you said, and the reply is always the same sentence | Nothing is wrong. The demo's stub returns one fixed sentence for any audio. Move to `--profile local` for real transcription |
| The browser says the connection was refused | `tailscale serve status` is empty: the `tailscale serve --bg 8080` step was skipped, or it failed as above. **On macOS or Windows, suspect the platform note at the top of this quickstart instead** — there every container can report healthy while the bridge stays unreachable, and this row sends you the wrong way |
| The page loads but every turn fails, or `/ws` answers 403 | You opened `http://…` on another machine rather than the `https://…` tailnet URL, so nothing set the identity header. On `127.0.0.1` the microphone works but the WebSocket is still refused |
| `no trusted front end: set BRIDGE_TRUST_PROXY=tailscale` | That line is missing from `.env`, or you reached the bridge on `http://127.0.0.1:8080` instead of through `tailscale serve` |
| `tailnet user not allowed` | `BRIDGE_ALLOWED_USERS` does not contain the login Tailscale sends. `tailscale whois` prints the exact string |
| The turn transcribes and replies in text, but nothing is spoken | On `SPEECH_CLIENT=openai`, a `TTS_VOICE` or `SPEECH_OPENAI_TTS_MODEL` the server does not know. There is no startup check for these, so they fail on the first turn; `curl http://127.0.0.1:8000/v1/models` lists what it has |
| `docker compose --profile demo logs -f` | Where every one of these is visible |

<!-- END: quickstart -->

## Start here

| Document | Purpose |
| --- | --- |
| `AGENTS.md` | **How to develop in this repo**, and a map of the rest of the docs |
| `ARCHITECTURE.md` | Runtime shape, where code goes, allowed imports, GPU rules |
| `docs/onprem-jarvis/spec-v0-1.md` | What to build and why |

## Shape of the system

The speech service runs on the GPU host. A bridge runs beside each
OpenClaw agent and serves the page; clients reach it over Tailscale
(`tailscale serve`), which supplies real HTTPS and therefore browser microphone
access without any certificate handling in code. `ARCHITECTURE.md` §1 has the
diagram.

| Path | Contents |
| --- | --- |
| `src/onprem_jarvis/` | The services: `speech`, `speech_worker`, `bridge` |
| `web/` | The browser client |
| `clients/obsidian/` | The Obsidian plug-in |
| `deploy/` | Dockerfile, Compose, systemd unit, runbooks |
| `reference/voice_models/` | The four frozen speech scripts the GPU worker imports at runtime, with verified checksums. You copy them into your own voice-models directory (`deploy/speech/GPU-INSTALL.md`); the models and virtualenv live there, not here |
| `docs/` | Design decisions, plans, spec and findings |

<!-- BEGIN threat model (bridge) -->
## Threat model: nothing but `tailscale serve` may front the bridge

The bridge has no password and no session cookie. It authenticates every
WebSocket and `/api/` request by one request header, `Tailscale-User-Login`,
and checks it against `BRIDGE_ALLOWED_USERS`. That header is trustworthy for
exactly one reason: `tailscale serve` authenticates the tailnet identity
itself and **overwrites** whatever the client sent. Nothing else in the chain
does that. Behind nginx, Caddy, a tunnel, or no proxy at all, any client can
simply send the header and be believed — and what is behind `/ws` is an agent
with shell tools, so a forged identity is a shell, not a leak.

So the deployment is pinned on both sides:

- **The bridge binds loopback only.** It refuses to start on any other
  address (`onprem_jarvis.bridge.trust`), because off loopback the header is settable
  by anything that can route to the port.
- **`BRIDGE_TRUST_PROXY=tailscale` must be set** for the header to be read at
  all. Unset — the default — the bridge trusts no front end and answers `/ws`
  and `/api/` with 403. There is deliberately no value for "some other proxy
  checked the user already": adding one means proving that proxy strips
  client-supplied identity headers.
- **Origin is checked too** (`BRIDGE_ALLOWED_ORIGINS`), so another page open
  in a tailnet browser cannot drive the agent, and a client that sends no
  `Origin` at all is refused.

What this does *not* defend against, stated plainly: another process on the
same machine as the bridge. It can reach the loopback port and set the header
itself. Treat shell access to the bridge's host as equivalent to agent access,
and do not co-host the bridge with untrusted local workloads.
<!-- END threat model (bridge) -->
