# Runbook: a second bridge, on the relay host, speaking through the GPU host

**Audience: whoever is bringing the relay host up.** The relay host runs its
own OpenClaw agent. This gives that agent the same voice page, with speech
still done on the GPU host's GPU over the tailnet.

Why it is split this way: the bridge has three local relationships — the gateway, the
Files tab's folders, and the voice session key — so it lives with the agent it
drives. Speech is the one thing it already reaches over HTTP, so it can stay
where the GPU is.

```mermaid
flowchart LR
    Phone["phone browser"] -->|"tailnet"| RelayBridge["relay host: bridge + web"]
    RelayBridge -->|"loopback"| RelayGW["relay host: OpenClaw gateway + agent"]
    RelayBridge -->|"tailnet HTTPS + token"| Speech["GPU host: speech"]
    Speech --> Worker["worker GPU"]
```

| | |
| --- | --- |
| Runs on the relay host | the bridge only, in Docker (`network_mode: host`) |
| Never on the relay host | the speech service, the models, the GPU lock |
| Reached at | `https://relay-host.<tailnet>.ts.net`, via `tailscale serve` |
| Prerequisite | `deploy/GPU-HOST-SETUP.md` has passed, and the GPU host's speech is exposed (`deploy/speech/RUNBOOK.md` section 6) |

## Order of work

The GPU host first, then the relay host. The relay host cannot be tested
without speech, and exposing speech is the step with the security decisions in
it.

| # | Where | Step | Done when |
| --- | --- | --- | --- |
| 1 | GPU host | `SPEECH_API_TOKEN`, restart, `tailscale serve --https=8443`, tailnet ACL if shared | `scripts/speech-expose.sh` ends with "Done" |
| 2 | Relay host | clone, fill `deploy/bridge/.env` | `scripts/bridge-preflight.sh` ends with "PREFLIGHT OK" |
| 3 | Relay host | `docker compose -f deploy/bridge/compose.yaml up -d --build`, `tailscale serve --bg 8080` | a voice turn in a browser, answered by the relay host's agent |

## 1. On the GPU host: expose speech

```bash
openssl rand -base64 32          # keep this; it goes in two .env files
$EDITOR .env                     # add SPEECH_API_TOKEN=<that value>
scripts/speech-expose.sh         # restarts, proves the token, runs tailscale serve
```

The script never prints or generates the token: you own it. It restarts
`onprem-jarvis-speech`, checks that `/health` is open and `/ready` is 401 without the
token and 200 with it, then runs `tailscale serve --bg --https=8443`. It
finishes by printing the two URLs to paste into the relay host's `.env`.

**The tailnet ACL is optional while the tailnet is only yours.** Tailscale's
default policy already keeps everything outside your own devices off port 8443,
and the token guards the GPU from anything that reaches it. Add the rule in
`deploy/speech/RUNBOOK.md` section 6, step 3 once someone else joins the
tailnet or the GPU host is shared.

The GPU host's own bridge keeps using `http://127.0.0.1:8090`, but needs the
same token: the gate covers loopback too (`deploy/speech/RUNBOOK.md` section 6).

## 2. On the relay host: checkout

```bash
cd ~/repos
git clone <this repo> && cd <this repo>
```

Nothing needs installing for the Docker path: the image is built here. The
base image `python:3.13-slim` is multi-arch, and every locked dependency has an
`aarch64` wheel whose hash is already in `requirements/bridge.lock`, so
`--require-hashes` is satisfied on arm64 without regenerating the lock.

## 2b. The short way: one script

Sections 3 and 4 can be done in one command, which is what to use on a
machine you are driving from a phone:

```bash
bash scripts/relay-bridge-up.sh [path-to-speech-token-file]
```

It fills both secrets in `deploy/bridge/.env`, runs the preflight, builds and
starts the bridge, fronts it with `tailscale serve`, and prints the URL to
open. It takes the gateway token from this machine's own OpenClaw config
(`gateway.auth.token`, since `gateway.auth.mode` is `token`) and the speech
token from the file you name (else Taildrop's inbox; `PASTE=1` to type it).
No secret is printed; only character counts. Safe to re-run.

Two things it works around:

- **`openclaw config get` masks secrets.** It returns a redaction string for
  `gateway.auth.token`, not the token. Writing that into the `.env` gives a
  restart loop logging `bridge.startup.failed` with "gateway token mismatch",
  which looks like a wrong token rather than a masked one. The script reads
  `openclaw config file` directly and refuses anything mask-shaped.
- **Taildrop and `tailscale serve` need root** unless `sudo tailscale set
  --operator=$USER` has been run. `tailscale serve` prints its permission
  error and still **exits 0**, so success has to be read from `serve status`,
  not the exit code. The script retries both under `sudo -n`.

Read sections 3 and 4 if it fails, or if you want to know what it did.

## 3. On the relay host: the `.env`

```bash
cp .env.example deploy/bridge/.env
$EDITOR deploy/bridge/.env
```

`deploy/bridge/.env`, not the repository root, because every command here and
every script (`bridge-preflight.sh`, `relay-bridge-up.sh`) uses the
`-f deploy/bridge/compose.yaml` form, and Compose substitutes `FILES_ROOT_*`
and `ATTACHMENTS_ROOT` from the `.env` beside the compose file it was given.
Mixing the two forms silently empties the Files tab and removes the paperclip
(`deploy/bridge/RUNBOOK.md` §0).

What to put in it, and where each value comes from:

| Variable | Value | Where to find it |
| --- | --- | --- |
| `AGENT_BACKEND` | `openclaw` | `.env.example` ships `echo` for the demo. Left at `echo` the bridge answers by repeating you and never opens the gateway, so section 5's exit test cannot pass |
| `OPENCLAW_GATEWAY_URL` | `http://127.0.0.1:18789` | the relay host's own gateway; the bridge drives the relay host's agent |
| `OPENCLAW_GATEWAY_TOKEN` | the relay host's gateway token | `operator.read` **and** `operator.write`, issued on the relay host. Not the GPU host's token |
| `OPENCLAW_SESSION_KEY` | e.g. `agent:main:voice` | `openclaw sessions list` on the relay host. A dedicated key, separate from any chat channel |
| `BRIDGE_ALLOWED_USERS` | your tailnet login | `tailscale status` (owner column), or `tailscale whois <your-device-ip>` |
| `STT_URL` / `TTS_URL` | the GPU host's tailnet speech URLs on `:8443` | printed by `scripts/speech-expose.sh` |
| `SPEECH_API_TOKEN` | the same value as the GPU host's | the token you generated in step 1 |
| `SPEECH_CLIENT_NAME` | `relay` | your choice; it labels this machine in the GPU host's speech logs |
| `BRIDGE_NAME` | `Relay` | optional; what the page calls this machine and its assistant (tab title, top left, replies). Default `Jarvis` |
| `FILES_ROOT_1` / `FILES_ROOT_2` | the relay host's folders | absolute paths that exist **on the relay host**. Leave a slot unset to use fewer, or both to turn the Files tab off |
| `ATTACHMENTS_ROOT` | a folder of its own on the relay host | where files you attach are copied, so the agent can read them. Absolute, and **mounted read-write**, unlike a Files root. Everything in it is deleted on End session and at startup, so give it a folder of its own and not your notes. Unset turns attachments off |

Two things that are easy to get wrong:

- **The gateway token is the relay host's, not the GPU host's.** The bridge
  talks to the agent on its own machine.
- **The folders are the relay host's.** The agent opens the exact paths the
  page shows, so a GPU-host path here would list files the relay host's agent
  cannot read.

Then check it:

```bash
scripts/bridge-preflight.sh
```

It reads the `.env` without printing secrets and checks each layer in turn:
the required variables, that something is listening on the relay host's
gateway port, that the GPU host's speech answers `/health` and accepts this
token on `/ready`, that the folder slots exist, that Tailscale is up. It
changes nothing. The bridge's own `/healthz` is expected to fail before the
first start.

## 4. On the relay host: start it

```bash
docker compose -f deploy/bridge/compose.yaml up -d --build   # about a minute on a small arm64 board
docker compose -f deploy/bridge/compose.yaml logs -f bridge
```

Expected log order:

```text
bridge.gateway.socket.opened
bridge.gateway.connected
bridge.server.listening
```

Then:

```bash
curl -s http://127.0.0.1:8080/healthz      # ok
tailscale serve --bg 8080                  # once; serve, never funnel
tailscale serve status
```

Exit codes if it does not come up: **2** bad config (`bridge.config.invalid`
names the variable), **1** the gateway (`bridge.startup.failed` with the
exception type), **0** a clean stop.

No Docker? The host fallback is in `deploy/bridge/RUNBOOK.md` section 2, and it
works the same on the relay host.

## 5. Exit test

Open `https://relay-host.<tailnet>.ts.net` and do one voice turn. It passes
when:

- the transcript is right — the GPU host transcribed it;
- the answer is the **relay host agent's**, not the GPU host's. Ask it
  something only the relay host's agent knows, such as what tools it has;
- the reply is spoken — the GPU host synthesized it;
- a `$skill` reference resolves, and a Files-tab attachment is a relay-host
  path the agent can actually open.

On the GPU host, confirm the attribution worked:

```bash
journalctl --user -u onprem-jarvis-speech -f | grep speech.request.served
# {"event":"speech.request.served","client":"relay","path":"/v1/audio/speech","status":200,...}
```

`client` is this bridge's `SPEECH_CLIENT_NAME`. That is how a GPU queue wait
gets pinned on one caller when several bridges and the host's other agents are
all sharing one resident worker.

One more check worth doing once, because the relay host's OpenClaw may be a
different version from the GPU host's (2026.10.4 on 2026-11-24): send `$weather` (or any skill
the relay host has) on a throwaway session key. The bridge does **not** require
`skills.status`, so an older gateway still starts — the Skills tab just says it
could not load them.

## Troubleshooting

| Symptom | Meaning | Do |
| --- | --- | --- |
| `ERR_CONNECTION_REFUSED` in the browser, ping works | Nothing is listening on 443 on the tailnet | `tailscale serve status` on the relay host. Empty means step 4's `tailscale serve --bg 8080` was never run. Otherwise the bridge is down: check its exit code |
| `bridge.config.invalid` | A variable is missing or malformed; the message names it | Fix that line in `deploy/bridge/.env`, then `up -d` again |
| `bridge.startup.failed` `GatewayConnectionError` | The relay host's gateway is not reachable on loopback | Start OpenClaw on the relay host. The preflight's section 2 checks this |
| Speech fails with HTTP 401 | The relay host's `SPEECH_API_TOKEN` is not the one the GPU host expects | Compare lengths, not values: both ends print only a character count. Re-paste from the same source |
| Speech fails, `000` from the preflight | Unreachable, not refused | The GPU host's `tailscale serve status` must list `:8443`. Then the tailnet ACL — if it excludes the relay host, the connection is dropped, not refused |
| 503 `gpu_busy` on the relay host, more than rarely | Several callers sharing one worker | The GPU host's `speech.request.served` log shows who is in front |
| Spoken replies lag the text noticeably | Off-LAN relay (DERP) rather than a direct tailnet path | `tailscale ping <gpu-host>` — "via DERP" means relayed. Still small next to 3-4 s of rendering |
| The Files tab is empty | `FILES_ROOT_*` unset, or set to a path that does not exist on the relay host | The preflight's section 4 checks this. Compose creates a missing bind source as an empty directory, so a typo looks like an empty folder |
| No paperclip in any client | `ATTACHMENTS_ROOT` unset, or this bridge's agent cannot open files. Both halves are needed: an attachment reaches the agent as a path, so a backend that cannot read one has nothing to do with it | `hello.ack` carries `capabilities.attachments`; the clients hide the paperclip when it is false |
| The page reloads itself after a pull | Its cached bundle is older than the rebuilt bridge | Expected, once. It only self-reloads when the bridge is newer; a *newer page* against an older bridge logs `web.app.version.behind` and waits, because reloading would re-fetch the same bundle |
| A tab sits silent and never gets `hello.ack` | Protocol mismatch the page cannot report: every frame the bridge sends fails its version guard | `docker compose logs` for `bridge.session.frame.rejected` with `code:"version"`; `peer_version` says which side is behind. Hard-reload the page, or pull on the host whose version is lower |

## What this does not do

- **Speech on the relay host.** No GPU, no models, no `.gpu.lock`. `STT_URL`
  and `TTS_URL` always point at the GPU host.
- **One page for both agents.** Use one bookmark per agent.
- **The relay host's agent using the GPU host's speech for its own channels.**
  Unchecked, and independent of this.
