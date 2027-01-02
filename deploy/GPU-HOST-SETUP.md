# Runbook: bring onprem-jarvis up on the GPU host

**Audience: the agent working on the GPU host.** This is the ordered first-run
guide. The per-component runbooks — `deploy/speech/RUNBOOK.md` and
`deploy/bridge/RUNBOOK.md` — hold the detail for each service; this file says
what order to do things in, what counts as passing, and what to report back.

Every unit test uses a fake for the GPU, the gateway and the browser. This
file checks those fakes against the real things, in order. Stop at the first
one that is wrong and report it; do not work around it to reach the next slice.

## Rules

- **Never upgrade OpenClaw to fix something.** The gateway client was written
  from 2026.8.2's source, and slice 2's probe is what confirms the version
  actually running: 2026.10.4 passed every check on 2026-11-24. If a
  capability check fails, report it with the version the probe printed; do
  not "fix" it by upgrading.
- **`reference/` is read only.** It is a byte-identical copy of the live
  speech scripts, verified by `SHA256SUMS`. Never edit or reformat it.
- **Never wrap the speech scripts in your own `flock`.** See
  `docs/design/design-speech-gpu-lock.md`.
- **Everything in this file runs on the GPU host.** A bridge on another machine
  is `deploy/RELAY-HOST-SETUP.md`, and comes after this file passes.
- Anything else of yours on this machine shares the GPU. An 8 GB card with two
  Whisper loads is an out-of-memory error, not a slowdown.

## 0. Checkout

```bash
cd ~/repos
git clone <this repo> && cd <this repo>
export JARVIS_CHECKOUT=$PWD

# Exact, hash-checked versions from the lock, then this package on top.
# (python3 -m venv needs the python3.X-venv package on Ubuntu; uv does not.)
#
# 3.14 is not a preference: scripts/lock-deps.sh resolves host.lock with
# --python-version 3.14, and a hash-pinned lock does not install on an older
# interpreter. `uv venv --python 3.14` downloads one if the system has none,
# so this works on a distribution whose /usr/bin/python3 is 3.12 or 3.13.
uv venv --python 3.14 .venv
uv pip sync --python .venv/bin/python requirements/host.lock
uv pip install --python .venv/bin/python --no-deps -e .
```

Confirm the Python and web-core tests are green here too:

```bash
.venv/bin/python -m pytest -q
node --test 'tests/unit/web/**/*.test.mjs'   # Node 22+
```

That is not the whole suite. `scripts/check.sh` is (`AGENTS.md` section 7):
it adds `ruff`, `mypy --strict`, coverage and the Obsidian plug-in, and it
needs `npm` on this host. Run it if this host is also used for development.

A failure here that the dev machine did not have is an environment difference
worth reporting before going further.

## 1. Speech service — does the GPU path work?

**Is there a `~/voice_models` yet?** If not, build it first with
`deploy/speech/GPU-INSTALL.md`: the four frozen scripts, the interpreter with
torch, and both checkpoints. That document ends in its own checklist, and the
last two of its boxes are the first two of this slice's. Come back here when
they pass. Nothing in this section can pass without it.

Then follow `deploy/speech/RUNBOOK.md` section 1, then its section 2 as far as
the foreground run (section 0 above already made the virtualenv that section
starts with), then the exit test in section 3. Leave the systemd unit until the
end of this slice. On that first foreground run,
**check `gpu_lock_path` in `speech.service.starting`**: it must be
`.gpu.lock` inside the live `~/voice_models`. Anywhere else, the service is not
serializing against the host's other GPU jobs. Stop and report.

### Slice 1 passes when

- [ ] `/health` returns `{"status":"ok"}`
- [ ] `/ready` returns `"ready": true` with every check true
- [ ] `POST /v1/audio/speech` returns an Ogg that `ffprobe` reports as
      `opus,48000,1`, and it is audible
- [ ] `POST /v1/audio/transcriptions` on that same file returns the text that
      was synthesized
- [ ] three concurrent transcriptions all succeed, finishing one after another
- [ ] `nvidia-smi` shows one `onprem_jarvis.speech_worker` process holding ~6.4 GiB
      (the resident engine; `SPEECH_ENGINE=cold` is the per-request fallback)

Record the measured times against the runbook's table. **Expect 0.62 seconds
of rendering per second of audio** -- about 2.7 s for 67 characters, matching
2.6-2.7 s on 2026-11-24. The spec's older fit, `1.33 s + 0.0773 s/char` (67
characters: about 6.5 s), was measured before the predictor CUDA graph landed
on 2026-10-15 and describes the rate it replaced. Do not use it as the budget:
it would pass a render that had doubled in cost. `deploy/speech/RUNBOOK.md`
§3 has both figures and the arithmetic between them.

Then install the systemd user unit (runbook section 2, no sudo) and confirm it
survives a `systemctl --user restart onprem-jarvis-speech`.

## 2. Gateway client — is the protocol right?

The gateway code was written from OpenClaw's source; this is where it meets
the real thing.

```bash
cd "$JARVIS_CHECKOUT"
cp .env.example deploy/bridge/.env
$EDITOR deploy/bridge/.env
```

`deploy/bridge/.env`, not the root, because the bring-up below uses the
`-f deploy/bridge/compose.yaml` form. If you also have a root `.env` from the
`docs/QUICKSTART.md` quickstart, read `deploy/bridge/RUNBOOK.md` §0 first: two env
files is a silent failure, not an error.

`.env.example` ships as the demo configuration, so four lines have to change
before slice 3's bridge will start and answer:

| Line | To | Why |
| --- | --- | --- |
| `BRIDGE_ALLOWED_USERS=` | your tailnet login | **Required.** Empty is a config error: the bridge logs `bridge.config.invalid` and exits 2. `tailscale status` (owner column of your own device), or `tailscale whois <your-device-ip>` |
| `AGENT_BACKEND=echo` | `AGENT_BACKEND=openclaw` | `echo` says the reply back and never opens the gateway, so slice 3 would pass with no agent behind it |
| `#OPENCLAW_GATEWAY_TOKEN=` | the gateway token, uncommented | `openclaw config file` prints the config holding it under `gateway.auth.token`; `openclaw config get` masks it |
| `#OPENCLAW_SESSION_KEY=` | a voice-only key, uncommented | `openclaw sessions list` shows the existing ones |

`STT_URL` and `TTS_URL` already point at `127.0.0.1:8090`, which is where
section 1's speech service listens, so on this single host they need no edit.
Leave `BRIDGE_TRUST_PROXY=tailscale` as it is and make sure section 3's
`tailscale serve` really is in front: without a front end it trusts, the
bridge answers 403 on `/ws` and `/api/` and logs
`bridge.server.proxy.untrusted`.

The token needs **both** `operator.read` and `operator.write`. Use a session
key that is **not** an everyday chat session of the agent's — the voice session
is deliberately separate, so a test prompt never lands in a real chat history.

```bash
.venv/bin/python scripts/gateway-probe.py --env deploy/bridge/.env
```

The probe connects, prints the server version and every required method and
event with `ok` or `MISS`, sends one prompt, and streams the reply with
timings. It exits 0 only on success.

### Slice 2 passes when

- [ ] `connect` succeeds with no device pairing (the loopback trusted-backend
      exception) and prints a server version
- [ ] all six methods and both events print `ok`, not `MISS`
- [ ] the prompt produces `delta` events and then one `final`
- [ ] `--abort-after 2` stops the run; the gateway does not keep streaming

Then confirm tool events arrive, because **a missing `tool-events` cap fails
silently** — the gateway simply sends no tool events and reports no error:

```bash
.venv/bin/python scripts/gateway-probe.py \
  --prompt 'List the files in your working directory, then say done.'
# expect at least one 'tool' line
```

If the reply arrives but no tool line ever does, that is the silent-failure
trap. Report it; do not remove `CLIENT_CAPS` from `gateway_frames.py`.

**If any method prints `MISS`:** stop. Report which one, with the server
version. Do not upgrade OpenClaw. The fix is a decision, not a command.

## 3. Text turn in a laptop browser

```bash
docker compose -f deploy/bridge/compose.yaml up -d --build
curl -s http://127.0.0.1:8080/healthz          # ok
tailscale serve --bg 8080                      # serve, NOT funnel
tailscale serve status
```

Open `https://gpu-host.<tailnet>.ts.net` from the laptop. Expect in the bridge
log, in order: `bridge.gateway.socket.opened`, `bridge.gateway.connected`,
`bridge.server.listening`, then `bridge.session.opened` and
`bridge.session.hello` per browser.

`/ws` admits a browser only if its `Origin` matches `Host` or
`X-Forwarded-Host` (or is in `BRIDGE_ALLOWED_ORIGINS`) **and** its
`Tailscale-User-Login` (set by `tailscale serve`, which replaces any forged
value) is in `BRIDGE_ALLOWED_USERS`. A refused page logs
`bridge.server.origin.rejected` or `bridge.server.user.rejected`; fix the
allowlist rather than disabling either check.

### Slice 3 passes when

- [ ] the page loads over HTTPS on the tailnet
- [ ] typing a message shows the reply streaming in, word by word
- [ ] the status line moves idle -> thinking -> idle
- [ ] no `origin.rejected` or `user.rejected` in the log

## 4. Spoken reply

With the real speech service running (not the stub), the same typed message
should now also play as audio.

### Slice 4 passes when

- [ ] a typed message produces an audible spoken reply
- [ ] time from send to first audio is recorded, and is in the range the
      measured fit predicts for that reply's length
- [ ] `systemctl --user stop onprem-jarvis-speech`, then a turn: the reply
      **text** still arrives, followed by an `error` with code `tts_failed`.
      Text must never depend on speech working

## 5. Voice conversation — v0.1 done

Tap-to-talk in the laptop browser, end to end.

### Slice 5 passes when

- [ ] tap, speak, tap again: the transcript appears and matches what was said
- [ ] the agent's reply plays as audio
- [ ] three consecutive turns work without a reload
- [ ] mid-turn, Stop aborts and the UI returns to idle
- [ ] the transcript shows **only the user's words** — the brief instruction is
      prefixed to the agent-bound message and must never be displayed
      (`docs/design/design-bridge-brief-prompt.md`)

## 5b. The phone

Same URL on the phone over the tailnet. No new code is expected.

iOS WebKit records **mp4/AAC**, not webm/Opus, and Chrome on iOS is WebKit
too. The client reports the MIME type it actually produced and the speech
service maps it to a file suffix for PyAV, which probes content anyway.

### Slice 5b passes when

- [ ] the page loads and the mic is permitted on the phone
- [ ] a voice turn transcribes correctly; the log shows the mime the phone sent
- [ ] the reply plays through the phone speaker

## Reporting back

For each slice, report: pass or fail, the measured timings, and the exact log
lines for anything unexpected. On a failure, report the state you reached and
stop — do not carry on to the next slice.

Worth flagging even on a pass:

- synthesis slower than 0.62 s per second of audio, or much slower than the
  2026-11-24 figures in section 1
- any `wait_ms` on the GPU lock large enough to suggest contention with
  another job on the card
- the MIME type the phone reports

Anything learned that a future agent would need goes in `docs/` — a design
note for a decision, a row in `docs/tech-debt.md` for a shortcut. See
`AGENTS.md`.
