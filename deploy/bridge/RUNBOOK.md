# Runbook: the onprem-jarvis bridge

> Setting the GPU host up for the first time? Start with
> **`deploy/GPU-HOST-SETUP.md`**. This file is the detail for one component.

The bridge serves the browser page and its WebSocket, and orchestrates one turn
at a time between the browser, the agent and the speech service. The agent is
this machine's OpenClaw gateway unless `AGENT_BACKEND` says otherwise
(`.env.example` at the repository root).

**One bridge per machine that runs an OpenClaw agent.** The gateway, the Files
tab's folders and the voice session key all belong to that machine, so the
bridge sits with the agent it drives. Speech is the one thing it reaches over
HTTP, so it can stay on the GPU host. For a second machine, bring it up
with **`deploy/RELAY-HOST-SETUP.md`**; everything below applies to either.

| | |
| --- | --- |
| Listens | `127.0.0.1:${BRIDGE_PORT}` (default 8080), plain HTTP, loopback only |
| Routes | `/` static `web/`, `/ws` WebSocket, `/api/sessions` turn history, `/healthz` liveness |
| Talks to | gateway `ws://127.0.0.1:18789` (always this machine's), speech on loopback or the GPU host's over the tailnet |
| Fronted by | `tailscale serve --bg 8080` → `https://<this machine>.<tailnet>.ts.net` |
| Logs | JSON lines on stderr, one event per line (`bridge.*`) |

## 0. Where the compose file and the `.env` live now

There is **one** compose file, `compose.yaml` at the repository root, with
profiles for the demo and local-model setups (`docs/QUICKSTART.md`). The
OpenClaw deployment this runbook describes is the profile-less one: plain
`docker compose up -d --build` starts the bridge and nothing else, exactly as
before.

`deploy/bridge/compose.yaml` still exists and forwards to it, so every
`-f deploy/bridge/compose.yaml` command below and in `scripts/` keeps working.

The `.env` may live at the repository root (what the quickstart uses) or at
`deploy/bridge/.env` (where it used to, and where `scripts/bridge-preflight.sh`,
`scripts/relay-bridge-up.sh` and `scripts/gateway-probe.py` still look). As
the bridge's **environment**, both are read: `compose.yaml` lists them as two
`env_file` entries in that order, so `deploy/bridge/.env` wins a key set in
both.

**The compose path decides which one is substituted, and that is the gotcha.**
`FILES_ROOT_1`, `FILES_ROOT_2`, `ATTACHMENTS_ROOT`, `BRIDGE_USER` and
`BRIDGE_LOG_DIR` are not only passed to the bridge: they are substituted into
`compose.yaml` itself, to build the mounts. Compose substitutes from the `.env`
beside the compose file you pass, so:

| You run | Substitution reads | Project / volume |
| --- | --- | --- |
| `docker compose ...` at the root | the root `.env` | `onprem-jarvis`, `onprem-jarvis_bridge-state` |
| `docker compose -f deploy/bridge/compose.yaml ...` | `deploy/bridge/.env` | `bridge`, `bridge_bridge-state` |

So keep those five in the `.env` beside the compose file you actually use.
Put them in the other one and nothing complains: the Files tab is simply
empty, no paperclip appears, and no log file is written, because the mounts
fell back to the throwaway paths `compose.yaml` uses when they are unset. If
you want both forms to work, make them one file:

```bash
# Fails with "File exists" if the quickstart already made a root .env.
# Check what is there before replacing either file.
ls -l .env deploy/bridge/.env 2>/dev/null
rm .env && ln -s deploy/bridge/.env .env
```

Compare them first if both hold real values. `rm` here throws away whichever
one you remove, and the root file is the one the quickstart told you to edit.

One more thing before switching an existing machine to the root form: the
project name also names the state volume, per the table above. Switching
starts from an empty state directory — a new voice session key and no turn
history. Either stay on the `-f` form, or copy the volume across first.

## 1. Configure

```bash
cd ~/repos/onprem-jarvis            # wherever the repo is checked out
cp .env.example deploy/bridge/.env
$EDITOR deploy/bridge/.env
```

`deploy/bridge/.env`, not the root, because every command in this runbook
uses the `-f deploy/bridge/compose.yaml` form and §0 explains why those two
must match.

**If you already ran the quickstart in `docs/QUICKSTART.md`, you have a root `.env`
too.** You now have two env files and two Compose projects. Nothing warns
you: the bridge reads both, `deploy/bridge/.env` wins a duplicate key, and
the five substituted variables come from whichever file sits beside the
compose path you typed. Either finish this runbook and stop using the bare
`docker compose` form, or make them one file (§0).

`.env.example` ships configured for the demo profile, so for an OpenClaw
bridge: set `BRIDGE_ALLOWED_USERS`, change `AGENT_BACKEND=echo` to
`AGENT_BACKEND=openclaw`, uncomment the `OPENCLAW_*` block, and point
`STT_URL`/`TTS_URL` at your speech service.

`BRIDGE_ALLOWED_USERS` is the one value with no default. Left empty, the
bridge does not start at all: it logs `bridge.config.invalid` naming it and
exits 2. It is your tailnet login, from `tailscale status` (the owner column
of your own device) or `tailscale whois <your-device-ip>`.

Leave `BRIDGE_TRUST_PROXY=tailscale` as it is, and make sure section 3's
`tailscale serve` really is in front. Without that line the bridge answers
403 on `/ws` and `/api/`, because it will not believe a
`Tailscale-User-Login` header that no front end it trusts has overwritten.

### Which speech client

`SPEECH_CLIENT` picks who hears and speaks, the same way `AGENT_BACKEND`
picks who answers. `docs/design/design-speech-client-modes.md` is the
decision; this is the deployment summary.

| `SPEECH_CLIENT` | Use it for | Settings it needs |
| --- | --- | --- |
| `jarvis` (default) | this project's speech service, and the demo stub | `STT_URL`, `TTS_URL`, and `SPEECH_API_TOKEN` when the service is not on loopback |
| `openai` | any OpenAI-compatible speech server, Speaches included | `SPEECH_OPENAI_BASE_URL`, `SPEECH_OPENAI_TTS_MODEL`, `SPEECH_OPENAI_STT_MODEL`, optionally `SPEECH_OPENAI_API_KEY` and `SPEECH_OPENAI_MAX_SPOKEN_CHARS` |
| `none` | text only, no speech anywhere | nothing |

`TTS_VOICE` and `SPEECH_CLIENT_NAME` are read in every mode. Two things that
cost an evening if missed:

- **Voice names are not portable.** `Aiden` is a Qwen speaker and `af_heart`
  is a Kokoro one; one `TTS_VOICE` cannot be right for both engines, so it
  changes whenever `SPEECH_CLIENT` does.
- **`openai` mode has no startup check.** The chat backend calls `GET
  /models` at boot and names a missing model; the speech client does not
  yet, so a wrong model or voice name is a failed first turn rather than a
  refused start. Check the names before you go looking for a bug.

The token needs `operator.read` **and** `operator.write`. v0.1 uses the shared
gateway token over loopback, which the gateway allows for a
`gateway-client`/`backend` client with no device identity. That only holds on a
direct loopback connection — see `docs/tech-debt.md` before exposing anything.

## 2. Start (Compose, the normal path)

```bash
docker compose -f deploy/bridge/compose.yaml up -d --build
docker compose -f deploy/bridge/compose.yaml logs -f bridge
```

Host networking is required: gateway and speech are loopback-only on the host.

### Host fallback (no Docker)

```bash
# The lock and the interpreter must match, or the hashes fail: bridge.lock is
# resolved for 3.13 and host.lock for 3.14 (scripts/lock-deps.sh).
uv venv --python 3.13 .venv
uv pip sync --python .venv/bin/python requirements/bridge.lock
uv pip install --python .venv/bin/python --no-deps -e .
BRIDGE_ENV_FILE=deploy/bridge/.env .venv/bin/python -m onprem_jarvis.bridge
```

## 3. Verify

```bash
curl -s http://127.0.0.1:8080/healthz          # -> ok
tailscale serve --bg 8080                      # once; serve, never funnel
```

Then open `https://<this machine>.<tailnet>.ts.net` from a browser on the
tailnet — `tailscale serve status` prints the exact URL. In the logs expect,
in order: `bridge.gateway.socket.opened`, `bridge.gateway.connected` (with
`server_version`), `bridge.server.listening`, then per browser
`bridge.session.opened` and `bridge.session.hello`.

Exit codes: `0` clean stop, `1` startup failed (gateway), `2` bad config.

A healthy container proves the process started, not that it holds the commit
you just wrote. After any change under `src/`, rebuild and then check the code
the container actually runs:

```bash
docker compose -f deploy/bridge/compose.yaml up -d --build bridge
docker exec bridge-bridge-1 python -c "import onprem_jarvis; print(onprem_jarvis.__file__)"
```

Rebuild through the same compose path this bridge was started with. The root
form is a different project (§0), so it would build a *second* bridge —
`onprem-jarvis-bridge-1` — which then fights this one for `BRIDGE_PORT`
(`deploy/tracing/RUNBOOK.md` has that story), and the `docker exec` above
would still be reading the old container.

Seen on 2026-11-16: a bridge built before the history's `attachments` column
answered `/api/sessions/{key}/turns` without it, so every page rebuilt its
transcript from that answer and dropped the attachment chips a newer client
had just drawn. Nothing was unhealthy, and nothing logged a warning.

## 4. Without the GPU: the stub speech service

`deploy/bridge/stub_speech.py` speaks the speech service's HTTP contract and
returns a fixed transcript and a fixture Ogg file. Stdlib only.

```bash
python3 deploy/bridge/stub_speech.py --port 8090             # normal
python3 deploy/bridge/stub_speech.py --port 8090 --fail-tts  # force TTS 503s
```

With `--fail-tts`, a turn must still show the full reply text (`reply.final`)
followed by an `error` with code `tts_failed`.

## 5. Troubleshooting by log event

| Event / symptom | Meaning | Do |
| --- | --- | --- |
| `bridge.config.invalid` | A variable is missing or malformed; the message names it | Fix `.env` |
| `bridge.log.file.enabled` | The durable JSON log is on, at the `path` it names | Informational, and the one line that proves a rebuild will not erase the log (`deploy/logging/RUNBOOK.md`) |
| `bridge.startup.failed` `GatewayCapabilityError` | `hello-ok` lacks a required method/event | Check OpenClaw version and token scopes; do not upgrade one host alone |
| `bridge.startup.failed` `GatewayConnectionError` "no connect.challenge" | URL reaches something that is not the gateway | Check `OPENCLAW_GATEWAY_URL` |
| `bridge.startup.failed` `GatewayRequestError` `UNAUTHORIZED`/`FORBIDDEN` | Token wrong or missing a scope | Re-issue a token with `operator.read` + `operator.write` |
| `bridge.server.origin.rejected` | A `/ws` upgrade had no `Origin` (a non-browser client) or one matching neither `Host` nor `X-Forwarded-Host` nor `BRIDGE_ALLOWED_ORIGINS` | Expected for scripts and other sites. An app such as Obsidian logs its origin here; add it to `BRIDGE_ALLOWED_ORIGINS` if it is yours |
| `bridge.server.user.rejected` | The `Tailscale-User-Login` header was missing (`identity_present: false`: not via `tailscale serve`, or a tagged device) or not in `BRIDGE_ALLOWED_USERS` | Add the login to `BRIDGE_ALLOWED_USERS` if it is you; the log never shows the login |
| `bridge.gateway.frames.gap` | Frames were lost on the gateway connection | Informational; active runs reconcile from `chat.history` |
| `bridge.gateway.reply.diverged` | Gateway replaced streamed text; deltas stop, final is authoritative | Informational |
| `bridge.turn.error.sent` `tts_failed` | Speech synthesis failed; the text was delivered | Check the speech service |
| `bridge.session.ready.recovered` | A page that connected while the gateway was down was told it is ready now | Informational; `checks` says how many 5 s re-checks it took |
| `bridge.voice_session.rotated` | End session moved the voice to a fresh conversation; `key` is the new session key | Informational; the old conversation is kept on the gateway under its old key |
| `bridge.voice_session.save.failed` | The new key could not be saved to `BRIDGE_STATE_DIR` | The reset still works, but a restart returns to the previous key. Check the `bridge-state` volume |
| `bridge.history.unavailable` | `history.sqlite3` in `BRIDGE_STATE_DIR` could not be opened | Voice works; the transcript and Past sessions do not survive a reload. Check the `bridge-state` volume |
| `bridge.history.save.failed` | A finished turn could not be saved to the history | The turn itself was fine; check disk space on the `bridge-state` volume |
| `bridge.history.swept` | The hourly sweep ran; `sessions` is how many idle for over 5 days it deleted | Informational. Only Jarvis's copies go; the agent's conversation stays on the gateway |
| `bridge.voice_session.state.ignored` | The saved key was unreadable or belongs to a different `OPENCLAW_SESSION_KEY` | The bridge uses `OPENCLAW_SESSION_KEY` itself; expected after changing it |
| `bridge.session.frame.rejected` `code:"version"` | The page speaks another protocol version; `peer_version` is which | A cached bundle after a rebuild. The page reloads itself when the bridge is the newer side; if `peer_version` is *higher* than the bridge's, this host needs the pull |
| `bridge.session.frame.rejected` `code:"protocol"` | A frame was malformed; `reason` names the field | Not a version mismatch (that logs `version`). A hand-written client, or a genuine bug |
| `bridge.skills.listed` | The Skills tab asked for skills; `skills` is how many are usable | Informational. 0 means no eligible, user-invocable skills |
| `bridge.skills.unavailable` | `skills.status` failed (gateway down or slow) | The page offers refresh; a turn with attached skills goes ahead without them |
| `bridge.turn.context.dropped` | Skills attached to a turn were not usable (stale page, removed skill); `skills` counts them | Expected after a skill is removed; never names them |
| `bridge.files.scanned` | Startup read the Files roots; `entries` in all | Informational; a sudden drop means a mount is missing |
| `bridge.files.changed` | A name was added, removed or renamed under a root; `version` is the new tree version | Informational; content edits do not log |
| `bridge.files.synced` | A page caught up; `snapshot` says whether it needed the whole tree | Frequent `snapshot: true` after reconnects is normal across bridge restarts |
| `bridge.files.sync.refused` | A page asked for a root that is not in `BRIDGE_FILE_ROOTS` | A stale page after the roots changed; reload |
| `bridge.files.truncated` | A root holds more than 20,000 visible entries | Narrow the root or add the noisy folder to `IGNORED_NAMES` |
| `bridge.files.follower.dropped` | Sending a delta to a page failed; that page stops getting deltas | Expected when a phone sleeps; it resyncs on return |
| `web.files.resync` (as `bridge.client.files.resync`) | The page's tree did not match the bridge's (`outcome`: `gap`, `mismatch`, `unfit`) and it fetched a fresh snapshot | Occasional `gap` is normal; repeated `mismatch` means the two hash implementations disagree |
| `web.transport.connection.stale` (as `bridge.client.transport.connection.stale`) | The page heard nothing, not even a heartbeat, for 25 s and reconnected | Occasional on cellular; frequent means the network path or the bridge's heartbeat is failing |
| `bridge.turn.silent` | The reply had nothing speakable (only code, tables, links), so no audio was made | Expected; the text is the whole answer |
| `bridge.turn.error.sent` `stt_failed` | Transcription failed; the user can retry | Check the speech service |
| `bridge.turn.error.sent` `gateway_unavailable` | Gateway dropped or timed out mid-turn | Next turn reconnects automatically |
| `bridge.redaction.applied` | A secret-shaped string was removed before the browser | Expected occasionally; count only, never content |
| `bridge.client.*` | An event from the browser (`web/core/diagnostics.js`), e.g. `bridge.client.player.playback.failed` with the `error` name | Read it like a browser console line; fields are allowlisted, never text |
| `bridge.client.log.throttled` | One browser sent over 30 events in a minute; the rest of that minute is dropped | A page stuck in a loop; reload it |
| No tool activity ever shown | `caps` lacks `tool-events` | It is hard-coded in `gateway_frames.CLIENT_CAPS`; do not remove it |

## 6. Keep the log

`docker logs` dies with the container, so `docker compose up -d --build`
erases it — that cost 13 days of phone turns on 2026-11-29. Extract it before
any rebuild, and turn on the durable file sink
(`deploy/logging/RUNBOOK.md`), which keeps 90 days on the host:

```bash
docker logs bridge-bridge-1 > ~/bridge-$(date +%F).log 2>&1
```

## 7. Stop

```bash
docker compose -f deploy/bridge/compose.yaml down
```

Stopping aborts any in-flight turn's gateway run (`chat.abort`) as each browser
session closes.
