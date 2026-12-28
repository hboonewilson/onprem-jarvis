# Stranger test on macOS: where the quickstart stuck

Date: 2026-12-10. One run, one machine, by a coding agent given only the
working tree: no git history, no session notes, no maintainer memory.
Related: [the open-source plan](../plans/active/plan-open-source.md), whose
exit test is "a stranger's clone reaches a spoken reply in ≤10 min".

## Result

The quickstart in `README.md` reached a spoken reply, but **not as written**.
Two steps failed before it did, and one of them has no documented way out on
macOS. With an undocumented workaround the demo was up and one voice turn had
passed through the `tailscale serve` URL about three minutes after the first
`docker compose up`. The maintainer then pressed the microphone button on a
laptop and an iPhone on the tailnet, and both worked.

So the ten-minute budget holds on time and fails on instructions: a stranger
on a Mac who follows the README alone stops at stuck point 2.

## The machine

| | |
| --- | --- |
| OS | macOS, arm64 |
| Docker | Docker Desktop 4.55.0, engine 29.1.3, Compose v2.40.3 |
| Tailscale | 1.104.1, HTTPS Certificates and MagicDNS already on |
| Python tooling | `uv` on `PATH`; Node 18 (too old for the `web/` tests, not needed here) |

Docker Desktop's "Enable host networking" setting was not changed and its
state could not be read. The behaviour in stuck point 2 is consistent with it
being off, which is the default.

## What was run

Exactly the README block: `cp .env.example .env`, set
`BRIDGE_ALLOWED_USERS`, `docker compose --profile demo up -d --build`,
`tailscale serve --bg 8080`, `tailscale serve status`. Then the three lines
in `CONTRIBUTING.md` that build `.venv`, and
`JARVIS_DEMO_IT=1 .venv/bin/python -m pytest tests/integration -q`.

## Stuck points

Ordered by how completely each one stops a stranger. Each has what was seen,
the evidence, and a suggested fix. The fixes are the testing agent's
suggestions, not decisions.

### 1. The first `up --build` fails: two services build one image tag

**Seen.** The documented command exited non-zero on a machine with no cached
image:

```text
#15 ERROR: image "docker.io/library/onprem-jarvis-bridge:local": already exists
target speech-stub: failed to solve: image "docker.io/library/onprem-jarvis-bridge:local": already exists
```

**Cause.** In `compose.yaml`, `bridge` and `speech-stub` each carry a
`build:` block and both name `image: onprem-jarvis-bridge:local`. Compose
builds them in parallel and the second export collides with the first. Docker
Desktop uses the containerd image store, which is where the collision is an
error rather than a silent overwrite.

**Way out found.** Running the identical command a second time worked,
because the image was cached. Nothing in the README's "If it does not come
up" table says so.

**Suggested fix.** Give `speech-stub` no `build:` block: keep `image:` and
add `depends_on: [bridge]` (or `pull_policy: never`), so one service builds
and the other reuses. `tests/integration/test_demo_profile.py` overrides both
services to the same `demo-it` tag and so has the same race.

**Done when.** `docker compose --profile demo up -d --build` succeeds on the
first run after `docker image rm onprem-jarvis-bridge:local` and a builder
prune, on Docker Desktop.

### 2. On macOS the bridge is unreachable: host networking is the VM's

**Seen.** Both containers started, `bridge` reported `healthy`, the log
showed `bridge.server.listening` on `127.0.0.1:8080`, and from the Mac:

```text
curl: (7) Failed to connect to 127.0.0.1 port 8080 after 0 ms: Couldn't connect to server
```

From inside the container, `http://127.0.0.1:8080/healthz` answered `ok`.

**Cause.** Every service uses `network_mode: host`. On Linux that is the
machine's loopback. On Docker Desktop for Mac it is the loopback of Docker's
Linux VM, so nothing on the Mac, including `tailscale serve`, can reach it.

**What the docs say.** Nothing. No document on the quickstart path mentions
macOS, Docker Desktop, or Windows. `compose.yaml` explains why host
networking was chosen and does not say where it does not work. The README's
symptom table has "the browser says the connection was refused" and blames a
skipped `tailscale serve`, which sends the reader the wrong way.

**Way out found.** A Compose override, outside the documentation, that moves
the demo to an ordinary Docker network, publishes one port on the Mac's
loopback only, and forwards it to the bridge's own loopback so the bridge
still binds `127.0.0.1` and still refuses to start anywhere else:

```yaml
services:
  bridge:
    network_mode: bridge
    ports:
      - "127.0.0.1:8080:18081"
  speech-stub:
    network_mode: "service:bridge"
  mac-forward:
    profiles: [demo]
    image: onprem-jarvis-bridge:local
    network_mode: "service:bridge"
    healthcheck:
      disable: true
    command: ["python", "/opt/fwd.py"]
    volumes:
      - ./fwd.py:/opt/fwd.py:ro
    restart: unless-stopped
```

`fwd.py` was a 25-line `asyncio` TCP forwarder from `0.0.0.0:18081` to
`127.0.0.1:8080`, run from the bridge's own image so nothing new was pulled.
Started with
`docker compose -f compose.yaml -f mac-override.yaml --profile demo up -d`.

**Not tried.** Docker Desktop's "Enable host networking" setting, which may
make the README work unchanged. It is a global setting on the user's machine
and needs a Docker restart, so the test left it alone. Someone should try it
before choosing a fix.

**Suggested fix, one of.** (a) State up front that the quickstart is
Linux-only, and name what a Mac user does instead. (b) Document the Docker
Desktop setting, if it is confirmed to work. (c) Ship a supported override
for Docker Desktop. Whichever is chosen, the trust model in the README's
threat-model section has to stay true: the published port must be on loopback
only.

**Done when.** A Mac with Docker Desktop reaches a spoken reply from the
README alone, or the README says in its first screen that it cannot.

### 3. The stub's reply is not speech, though the README says you will hear it

**Seen.** The README promises "You should see and hear 'This is the stub
speech service.'" The transcript and the echoed text appear. The audio does
not say anything:

```text
deploy/bridge/stub_reply.ogg: 247 bytes, Opus, mono, duration 0.41 s, 4 kb/s
```

A turn's `bridge.turn.spoken` logged `audio_bytes: 247`, so that clip is the
whole spoken reply.

**Why it matters.** The demo exists to prove playback. A stranger who hears
nothing, or a blip, cannot tell a working demo from broken audio.

**Suggested fix.** Either replace the fixture with a real recording of the
sentence, or make the README say what is actually heard. If the fixture
changes, check what else reads it: the integration test streams the same file
as its microphone input.

**Done when.** What the README says you will hear is what comes out of the
speaker.

### 4. `speech-stub` is never healthy

**Seen.** `docker compose ps` showed `speech-stub` as `health: starting` and
then `unhealthy`, permanently, while it was serving correctly. Its health
log:

```text
KeyError: 'BRIDGE_PORT'
```

**Cause.** The stub runs the bridge's image and inherits its `HEALTHCHECK`,
which probes the bridge's `/healthz` using `BRIDGE_PORT`. The stub has no
`env_file`, so the variable is unset; and the stub serves `/health` and
`/ready`, not `/healthz`.

**Suggested fix.** Give `speech-stub` its own `healthcheck:` in
`compose.yaml` against `/health` on `STUB_SPEECH_PORT`, or disable it.

**Done when.** `docker compose --profile demo ps` shows no service that is
unhealthy while the demo works.

### 5. `tailscale status` does not show a usable login

**Seen.** `.env.example` and the README both say the login is in "the owner
column" of `tailscale status`. That column printed the login cut off at the
`@`, with no domain. Pasted into `BRIDGE_ALLOWED_USERS`, that would refuse
every turn with `tailnet user not allowed`. `tailscale whois <device-ip>`
printed the full login under `User: Name:`.

**Suggested fix.** Name `tailscale whois` as the way, in both places, and
drop or qualify `tailscale status`.

**Done when.** The one command the README gives prints a string that works
when pasted.

### 6. The timed integration test cannot pass on macOS, and takes 12 minutes to say so

**Seen.** `JARVIS_DEMO_IT=1 .venv/bin/python -m pytest tests/integration -q`
brought its own stack up, the bridge inside it was `healthy` and logged
`bridge.server.listening` on port 18080, and the run then sat silent for
about twelve minutes before all three tests errored in the fixture:

```text
AssertionError: the bridge never answered /healthz
ERROR test_demo_profile_comes_up_within_the_quickstart_budget
ERROR test_demo_profile_serves_the_browser_client
ERROR test_demo_profile_answers_a_voice_turn_with_transcript_and_audio
```

**Cause.** Stuck point 2 again: the test polls `127.0.0.1:18080` on the Mac
and the bridge is listening in Docker's VM. The wait is
`BUILD_BUDGET_S + READY_TIMEOUT_S`, 720 seconds, counted from the start of
`up`, so a bridge that is up and unreachable is waited on for the whole build
budget. The failure message prints the bridge's log, which shows a bridge
that started correctly, and says nothing about where to look.

It did tear its stack down afterwards, as its docstring promises.

**Suggested fix.** Whatever fixes stuck point 2 should be what this test
runs. Separately, start the readiness clock when `up` returns rather than
when it began, so an unreachable bridge fails in two minutes, and have the
failure say that a healthy container with no answer on the host port points
at host networking.

**Done when.** The test passes on Docker Desktop for Mac, or skips there with
a reason, and an unreachable bridge fails in about `READY_TIMEOUT_S`.

### 7. Small things

- `README.md`, under "What each step costs": "it is skipped unless you ask
  for it:" ends in a colon and is followed by a paragraph about the Python
  environment, not by the command. The two paragraphs read as if swapped.
- The README's clone line has `<owner>` as a placeholder. A stranger arriving
  from the repository page already has the URL, so this cost nothing here.

## What worked without help

- `.env.example` is clear that one value needs filling in, and which.
- The image built in under 15 seconds on this machine; the dependency install
  is as boring as the README says.
- `tailscale serve --bg 8080` worked first time and printed the URL.
- The three `uv` lines in `CONTRIBUTING.md` built a working `.venv` in 13
  seconds.
- Through the `tailscale serve` URL, one voice turn driven with
  `onprem_jarvis.latency.driver` returned `outcome: ok` with a transcript, a
  42-character reply and audio, 434 ms end to end. The identity header and
  origin check both passed with no extra configuration.

## What this run does not show

It is one machine. Linux was not tested, so stuck point 1 may not reproduce
on an engine without the containerd image store, and stuck point 2 does not
apply there. HTTPS Certificates and MagicDNS were already on in the tailnet,
so the README's two Tailscale warnings were not exercised. The page itself
and a real microphone were checked by the maintainer by hand, not by the
agent.
