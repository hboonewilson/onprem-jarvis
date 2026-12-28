# Runbook: speech service on the GPU host

> Setting the GPU host up for the first time? Start with
> **`deploy/GPU-HOST-SETUP.md`**, which puts the slices in order and says
> what counts as passing. This file is the detail for one component.

`onprem_jarvis.speech` is an HTTP boundary over the proven scripts in
`~/voice_models/`. By default it runs one resident worker under that install's
own interpreter, which keeps Whisper and Qwen loaded; the service's virtualenv
has no torch. Runs on the GPU host only.

| | |
| --- | --- |
| Listens | `127.0.0.1:8090`, loopback only |
| Unit | `onprem-jarvis-speech.service`, a systemd **user** unit of the account owning the speech install. Restarts need no sudo |
| Logs | `journalctl --user -u onprem-jarvis-speech -f`, one JSON object per line |
| Config | the repo's `.env`, read by the systemd unit as its `EnvironmentFile`. A foreground run reads only the process environment, so pass settings on the command line there. Every key is listed in `deploy/speech/speech.env.example` |
| GPU lock | `~/voice_models/.gpu.lock`, held by the resident worker for its whole life (per request with `SPEECH_ENGINE=cold`) |
| Reached from elsewhere | `tailscale serve --https=8443` plus `SPEECH_API_TOKEN`, for another machine's bridge (section 6) |

## 1. Prerequisites

The live speech install must be in place and must match the vendored
reference. **Building it for the first time?**
`deploy/speech/GPU-INSTALL.md` creates it from an empty home directory --
scripts, interpreter, checkpoints -- and hands back here at its step 5.

```bash
cd ~/voice_models
ls .venv/bin/python models/whisper-large-v3-turbo models/Qwen3-TTS-12Hz-0.6B-CustomVoice
sha256sum -c "$JARVIS_CHECKOUT/reference/voice_models/SHA256SUMS"   # all OK
nvidia-smi                                                          # card visible, idle
```

If the checksums differ, stop. The service assumes the reference scripts'
command-line contracts (`--plain`, `--output`, `--speaker`, `--instruct`).

## 2. Install

```bash
export JARVIS_CHECKOUT=/absolute/path/to/onprem-jarvis    # where you cloned it
cd "$JARVIS_CHECKOUT"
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

Run it once in the foreground to see it start:

```bash
.venv/bin/python -m onprem_jarvis.speech
# {"event":"speech.service.starting",...,"gpu_lock_path":"/home/<you>/voice_models/.gpu.lock"}
```

This foreground run does **not** read the repo's `.env` — only the unit does.
With the install anywhere but `$HOME/voice_models`, give the path here:
`SPEECH_VOICE_MODELS_DIR=/path/to/voice_models .venv/bin/python -m onprem_jarvis.speech`.
A `SPEECH_API_TOKEN` in `.env` is likewise not in force, so the log says
`"authenticated":false` and section 3's `curl` lines need no header.

**Check that `gpu_lock_path` is `.gpu.lock` inside the live install.** The
log prints it absolute, so compare it against `ls -d ~/voice_models`.
Any other path means the scripts are not the live install, and the service is
no longer serializing against the host's other GPU jobs. On an 8 GB card that
is an out-of-memory error, not a slowdown.

Then install it as a **user** unit, no sudo, as the account that owns
`~/voice_models` (the OpenClaw gateway runs the same way):

```bash
loginctl show-user "$(id -un)" -p Linger    # must say yes, or it won't start at boot
mkdir -p ~/.config/systemd/user
sed -e "s|@JARVIS_CHECKOUT@|$JARVIS_CHECKOUT|g" deploy/speech/onprem-jarvis-speech.service \
  > ~/.config/systemd/user/onprem-jarvis-speech.service
systemctl --user daemon-reload
systemctl --user enable --now onprem-jarvis-speech
systemctl --user status onprem-jarvis-speech
```

If `Linger` is `no`, enabling it is the one step that needs an administrator:
`sudo loginctl enable-linger <user>`. Without it the service still runs, but
only while that user is logged in.

## 3. Exit test

```bash
S=http://127.0.0.1:8090

curl -s $S/health                 # {"status":"ok"}
curl -s $S/ready | python3 -m json.tool   # "ready": true, every check true

# Text in, playable mono 48 kHz Ogg/Opus out.
curl -s -X POST $S/v1/audio/speech -H 'Content-Type: application/json' \
  -d '{"text":"Testing the Jarvis speech service.","voice":"Aiden"}' \
  -o /tmp/onprem-jarvis-tts.ogg -w '%{http_code} %{size_download} bytes\n'
ffprobe -v error -show_entries stream=codec_name,sample_rate,channels -of csv=p=0 /tmp/onprem-jarvis-tts.ogg
# opus,48000,1

# Audio in, sensible text out: round-trip the file just made.
curl -s -X POST $S/v1/audio/transcriptions -F file=@/tmp/onprem-jarvis-tts.ogg
# {"text":"Testing the Jarvis Speech Service."}   (Whisper capitalizes it; the words are what matter)

# Concurrent requests take turns on the one warm worker.
for i in 1 2 3; do curl -s -o /dev/null -w '%{http_code} %{time_total}s\n' \
  -X POST $S/v1/audio/transcriptions -F file=@/tmp/onprem-jarvis-tts.ogg & done; wait
# three 200s, finishing about 0.3 s apart (2026-10-15: 0.32 / 0.58 / 0.85 s)
```

With the default resident engine, `nvidia-smi` shows **one** process,
`python -m onprem_jarvis.speech_worker`, holding ~6.4 GiB for as long as the service
runs. That is expected: Whisper and Qwen stay loaded
(`docs/design/design-speech-resident-worker.md`). `/ready` stays 503 for the ~6 s the
worker takes to load, with `"worker": false`.

Measured on the GPU host, 2026-10-15, through HTTP:

| | Cold (`SPEECH_ENGINE=cold`) | Resident (default) |
| --- | --- | --- |
| Transcribe a 5 s clip | ~6.4 s | 0.26 s (0.7 s for the first after start) |
| Synthesize 67 characters | ~11 s | 6.6 s |
| Service start to ready | instant | ~6 s |

Measured again on 2026-11-24, resident: 67 characters synthesized in 2.6-2.7 s
and 34 in 1.5-2.1 s, a transcription in 0.19-0.40 s, and start to ready in
7-9 s.

**Synthesis is 2.4x faster than the table above, and the table is what is
stale.** The predictor CUDA graph (`34182bf`, 2026-10-15,
[[plan-predictor-cuda-graph]]) cut rendering from **1.21 to 0.62 seconds per
second of audio**, and the row above was measured before it landed that same
day. The arithmetic closes: 67 characters is about 4.4 s of audio, so 4.4 x
1.21 plus about 1.3 s of fixed cost is the old 6.6 s, and 4.4 x 0.62 is
2.7 s. **Expect 0.62 s per second of audio.** Slower than that is the thing
to report, and the old figures are history, not a budget.

Resident output is sample-identical to `render_longform_opus.py` for the same
text (decoded PCM matches; only the Ogg stream serial differs).

Cancellation: close the connection mid-synthesis and the log shows
`speech.client.disconnected` then `speech.request.cancelled` with
`stage: running`. The render stops at the next sentence-sized unit and the
worker stays loaded.

To check `/ready` is false without the models, point it at an empty directory:
`SPEECH_VOICE_MODELS_DIR=/tmp/empty SPEECH_PORT=8091 .venv/bin/python -m onprem_jarvis.speech`,
then `curl -s localhost:8091/ready` returns 503 with the missing checks.

## 4. API in brief

Full contract: `docs/design/design-speech-http-api.md`.

```text
POST /v1/audio/transcriptions   multipart field "file" -> {"text": "..."}
POST /v1/audio/speech           {"text" | "input": str, "voice"?: str} -> audio/ogg
POST /v1/audio/speech/segments  same body -> length-prefixed Ogg/Opus per unit, streamed
GET  /health                    200 {"status":"ok"}
GET  /ready                     200/503 {"ready": bool, "checks": {...}}
```

Errors: `{"error": {"code", "message", "retryable"}}`.

When `SPEECH_API_TOKEN` is set, every route but `/health` requires
`Authorization: Bearer <token>` and answers 401 `unauthorized` without it.
Section 6 covers that.

## 5. Troubleshooting

| Symptom | Meaning | Do |
| --- | --- | --- |
| `/ready` 503 | A listed check is `false` | Fix that path. `gpu_device` false means no `/dev/nvidia0`. `worker` false for ~6 s after start is normal |
| `speech.worker.start_failed` | The worker did not report ready within `SPEECH_WORKER_START_TIMEOUT_S` | Its stderr is in this log just above. Often something else holds `.gpu.lock`: `fuser -v ~/voice_models/.gpu.lock`. The next request retries |
| `speech.worker.discarded` `reason` | The worker was killed: `timed_out`, `fatal` (a CUDA fault), `exited`, `send_failed` | The next request starts a fresh one (~6 s). Repeated `fatal`: check `nvidia-smi` and the driver |
| `speech.request.cancelled` | The client hung up (a turn was aborted or superseded) | Expected; `stage: queued` never reached the GPU, `stage: running` stopped mid-render |
| A hand-run script hangs, then `Timed out waiting for the local speech GPU lock` | The resident worker holds `.gpu.lock` for its whole life | Stop the service first, or run with `SPEECH_ENGINE=cold` |
| 503 `gpu_busy` | The worker (or, cold, the GPU lock) stayed busy past `SPEECH_GPU_WAIT_S` | Retry. `speech.request.served` shows which `client` was in front. Cold and persistent: look for a stuck script with `ps -ef \| grep voice_models` |
| 504 `engine_timeout` | A script ran past its timeout and was killed | Often queued on the shared lock behind another job's long render. Check `fuser -v ~/voice_models/.gpu.lock` |
| 502 `engine_failed` | Cold: a script exited non-zero (`speech.script.failed` has `stderr_tail`). Resident: the worker failed or died; the message names the exception type | Reproduce by hand (below), after stopping the service |
| 400 `no_speakable_text` | Text was only code, tables, paths or URLs | Expected; the bridge still shows the text |
| 401 `unauthorized` | `SPEECH_API_TOKEN` is set here and the caller sent no token, or a different one | `speech.request.failed` names the `client`. Copy this machine's `SPEECH_API_TOKEN` into that bridge's `.env`. Both values are in `.env` files, so neither appears in any log |
| `speech.auth.disabled` at startup | No `SPEECH_API_TOKEN`: every route is open to anything that can reach the port | Fine while that is loopback only. Set the token before `tailscale serve` fronts this service (section 6) |

Reproduce a failure by hand, exactly as the service runs it:

```bash
cd ~/voice_models
.venv/bin/python transcribe_opus.py /tmp/onprem-jarvis-tts.ogg --plain
printf 'Hello from the GPU host.' > /tmp/t.txt
.venv/bin/python render_longform_opus.py /tmp/t.txt --output /tmp/t.ogg \
  --speaker Aiden --instruct 'Speak clearly in a calm, friendly tone.'
```

**Never** wrap the scripts in a second `flock` on `.gpu.lock` (in a shell
wrapper, a systemd `ExecStartPre`, or the service). The scripts take it
themselves, and an outer holder blocks them until their own lock timeout.
`docs/design/design-speech-gpu-lock.md` explains why.

Ignore the flash-attn warning (Turing cannot use it) and the SoX banner (Opus
is encoded through PyAV).

## 6. Exposing it to another machine's bridge

A bridge on another machine (the relay host) does speech here, over the
tailnet. The service itself stays on loopback; `tailscale serve` fronts it on a port of its
own, and a shared bearer token guards every route but `/health`.

Two layers: the token keeps anything that reaches the port from using the
GPU, and the tailnet's access rules decide who can reach the port at all. On a
tailnet where every device is yours and the policy is still Tailscale's default
(your own devices reach each other, nothing outside gets in), the second layer
is already in place and step 3 is optional. It matters once someone else is on
the tailnet or the GPU host is shared.

**1. The token.** Generate one, put it in the GPU host's `.env`, restart:

```bash
openssl rand -base64 32                        # 44 characters; 24 is the minimum
# add SPEECH_API_TOKEN=<that value> to the repo's .env on the GPU host
systemctl --user restart onprem-jarvis-speech
journalctl --user -u onprem-jarvis-speech -n 5 | grep authenticated
# "authenticated":true   -- if false, the variable did not reach the process
```

**The GPU host's own bridge needs the token too.** The gate covers loopback as
well, so the moment the service has a token, that bridge gets 401 on
every turn unless its `deploy/bridge/.env` has the same `SPEECH_API_TOKEN`
(and `SPEECH_CLIENT_NAME=gpu-host`). So the token goes in **three** places:
the repo's `.env` (the service), the GPU host's `deploy/bridge/.env`, and the
other machine's `deploy/bridge/.env`. Add it to the GPU host's bridge first,
rebuild that bridge (`docker compose -f deploy/bridge/compose.yaml up -d
--build`), then restart speech. Its one 401 window is then the few seconds
of the restart.

With no token set the service logs `speech.auth.disabled` at startup and serves
every route to anything that can reach the port. That is fine while only
loopback can; it is not fine once `tailscale serve` is on.

**2. `tailscale serve`, on its own port**, so the bridge keeps 443:

```bash
tailscale serve --bg --https=8443 http://127.0.0.1:8090
tailscale serve status        # 8443 -> http://127.0.0.1:8090, and the bridge on 443
```

`serve`, never `funnel`. Funnel would publish the GPU to the internet.

**3. A tailnet ACL (optional on a single-user tailnet)**, so only named
machines may reach that port. In the admin console's policy file
(login.tailscale.com/admin/acls), add a rule naming the GPU host and that one
port:

```jsonc
{"action": "accept", "src": ["<the relay host>"], "dst": ["<the GPU host>:8443"], "proto": "tcp"}
```

The rule only narrows anything once the default allow-all rule is gone, and
removing that rule also cuts every other path (the phone reaching the bridge on
:443, for one). So narrowing means writing rules for those paths too; don't
delete allow-all on its own.

**Exit test**, run from the other machine:

```bash
S=https://gpu-host.<tailnet>.ts.net:8443
curl -s $S/health                                     # {"status":"ok"} -- open by design
curl -s -o /dev/null -w '%{http_code}\n' $S/ready     # 401 without the token
curl -s -H "Authorization: Bearer $SPEECH_API_TOKEN" $S/ready | python3 -m json.tool
# "ready": true

curl -s -X POST $S/v1/audio/speech -H "Authorization: Bearer $SPEECH_API_TOKEN" \
  -H 'Content-Type: application/json' -d '{"text":"Speaking from the GPU host."}' \
  -o /tmp/remote.ogg -w '%{http_code} %{size_download} bytes\n'
```

Each served request logs `speech.request.served` with `client`, the name the
caller sent as `X-Jarvis-Client` (its `SPEECH_CLIENT_NAME`), its status and its
wall time. A refusal logs `speech.request.failed` with the same `client`. That
is how a GPU queue wait gets attributed to one bridge when the GPU host's own
bridge, the relay host's bridge and the host's other agents are all sharing one
worker. Tokens are never logged;
an unrecognisable client name is logged as `unknown`.

**Note on `/ready`.** The token covers it, so a local health check now needs the
header. `/health` does not, deliberately: liveness must work for anything that
can reach the port.

## 7. Stop, restart, roll back

```bash
systemctl --user restart onprem-jarvis-speech   # picks up code changes; ~6 s until /ready
systemctl --user stop onprem-jarvis-speech      # the worker is killed; its flock is released on exit
git -C "$JARVIS_CHECKOUT" checkout <known-good-sha> && systemctl --user restart onprem-jarvis-speech
```
