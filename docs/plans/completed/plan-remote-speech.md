# Plan: a bridge on another machine, speech on the GPU host

Status: **done** (2026-10-17). All three slices built and verified across both
machines: the relay host's bridge serves its own agent at
`https://relay-host.<tailnet>.ts.net/` and speaks through the GPU host's
token-gated speech on `:8443`. Runbook: `deploy/RELAY-HOST-SETUP.md`. The
result: `docs/design/design-two-host-relay.md`.

## The principle: the bridge lives with the agent, speech lives with the GPU

```mermaid
flowchart LR
    subgraph RelayPath["relay-host path"]
        Phone1["phone"] -->|"tailnet"| RelayBridge["relay host: bridge + web"]
        RelayBridge -->|"loopback"| RelayGW["relay host: OpenClaw gateway + agent"]
        RelayBridge -->|"tailnet HTTPS + token"| Speech["GPU host: onprem_jarvis.speech"]
        Speech --> Worker["worker GPU"]
    end

    subgraph GpuPath["GPU-host path, unchanged"]
        Phone2["phone"] -->|"tailnet"| GpuBridge["GPU host: bridge + web"]
        GpuBridge -->|"loopback"| GpuGW["GPU host: gateway"]
    end
```

The bridge has three local ties to the agent's machine: the loopback gateway,
the Files tab (the agent opens the exact paths the bridge lists), and the
voice session key. Speech is the one dependency it already reaches over HTTP.

Rejected: one bridge on the GPU host with an agent picker. It needs per-agent
gateways, sessions, skills and trees, and still cannot give the relay host's
agent a correct Files tab.

## What shipped

- **Speech:** `SPEECH_API_TOKEN` checked by `TokenGate` (`speech/auth.py`) on
  every route but `/health`, compared with `hmac.compare_digest`; 24
  characters minimum. The caller names itself in `X-Jarvis-Client`, sanitized
  to `[A-Za-z0-9._-]{1,32}`, and `speech.request.served` /
  `speech.request.failed` carry it. `speech/errors.py` gives the gate and the
  routes one error shape. Exposed with `tailscale serve` on `:8443`; the
  process stays on `127.0.0.1:8090`.
- **Bridge:** sends the token (redacted like the gateway token) and
  `SPEECH_CLIENT_NAME`, refused at config time if not loggable.
  `FILES_ROOT_1` / `FILES_ROOT_2` slots in `deploy/bridge/compose.yaml`; an
  unused slot mounts a throwaway path not in `BRIDGE_FILE_ROOTS`.
- **Tools:** `deploy/bridge/stub_speech.py --token`;
  `scripts/relay-bridge-up.sh` and `scripts/speech-expose.sh`, which report a
  token's length, never its value.
- The arm64 image builds on a small ARM relay host: every locked bridge dependency has an
  `aarch64` wheel hash in `requirements/bridge.lock`.

## Decision log

- **The gate is plain ASGI, not `BaseHTTPMiddleware`.** That one buffers the
  body, which breaks `Request.is_disconnected`, which is how the segment
  stream notices an abandoned turn.
- **`SPEECH_API_TOKEN` is optional, with a startup warning**
  (`speech.auth.disabled`), so the single-host loopback setup and the stub keep
  working.
- **The caller names itself; the service does not resolve addresses.** Names
  are stable; tailnet addresses are topology.
- **The relay host runs a bridge, and only a bridge.** Speech, the models and
  the GPU lock stay on the GPU host.
- **Deployment is a script, not a checklist.** Driven from a phone, a
  mistyped substitution looked like success and changed nothing.

## Gotchas

- `openclaw config get` masks secrets. Reading the gateway token that way
  writes the mask, and the bridge loops on "gateway token mismatch".
- Taildrop and `tailscale serve` need root unless `--operator` is set, and
  `serve` prints its permission error while exiting 0.
- `tailscale file get` is a move: testing it consumed the token. Do not test a
  destructive read path against live state.
- Two bridges and Telegram share one worker that serves one request at a time;
  the relay host's turn can queue behind the GPU host's own. Watch the queue-wait logs.
- Pull and rebuild both bridges together after a protocol change, or each page
  reloads into a mismatch.
- The tailnet ACL on `:8443` is optional while the tailnet is one person's
  (merged 2026-10-24); add it before anyone else joins.
