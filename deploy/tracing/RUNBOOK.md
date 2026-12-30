# Runbook: traces

The bridge and the speech service have been instrumented since v0.1. Every
span was discarded until this profile existed, because
`core/observability.py` drops spans unless `OTEL_EXPORTER_OTLP_ENDPOINT` is
set, and no env file set it. This turns them on.

```mermaid
flowchart LR
  bridge[bridge<br/>relay host] -->|OTLP/HTTP 4318| col[otel-collector]
  speech[speech service<br/>GPU host] -->|OTLP/HTTP 4318| col
  page[browser<br/>no spans yet] -.->|planned| col
  col -->|OTLP/gRPC 14317| jaeger[Jaeger all-in-one<br/>memory storage]
  jaeger --> ui[UI 16686]
```

## Bring it up

**Name the two services.** The bridge declares no profile, so a bare
`docker compose --profile tracing up -d` starts a bridge too — and on a host
whose bridge already runs under a different Compose project it starts a
*second* one, which then fights the first for `BRIDGE_PORT` and restart-loops.
This happened on 2026-11-29. The project name comes from the directory of the
compose file, so `deploy/bridge/compose.yaml` gives `bridge-bridge-1` while
the root file gives `onprem-jarvis-bridge-1`.

```bash
docker compose --profile tracing up -d otel-collector jaeger
curl -fsS http://127.0.0.1:13133/ && echo " collector ready"
```

If a duplicate bridge does appear, remove it and its empty state volume; the
original is the one with days of uptime:

```bash
docker ps -a --format '{{.Names}}\t{{.Status}}' | grep bridge
docker rm -f onprem-jarvis-bridge-1
docker volume rm onprem-jarvis_bridge-state
```

Then point the bridge at the collector. **First find out which env file and
which project this host's bridge uses**, because the next two commands differ
and guessing wrong is the duplicate-bridge failure above:

```bash
docker ps --format '{{.Names}}' | grep bridge   # onprem-jarvis-bridge-1, or bridge-bridge-1
ls -1 .env deploy/bridge/.env 2>/dev/null       # which env files exist
```

| Container name | Env file to edit | Compose path to restart with |
| --- | --- | --- |
| `onprem-jarvis-bridge-1` | `.env` at the root | `docker compose` |
| `bridge-bridge-1` | `deploy/bridge/.env` | `docker compose -f deploy/bridge/compose.yaml` |

A new install is the first row: `docs/QUICKSTART.md` has the reader create the root
`.env`, and `compose.yaml` calls `deploy/bridge/.env` the pre-2026-11
location an upgraded checkout keeps. **Do not create the file in the second
row if it does not already exist.** The bridge reads the root `.env` and then
`deploy/bridge/.env`, so a file you create by appending to it wins every key
from then on, silently and permanently.

Writing the root `.env`, which is the usual case:

```bash
grep -c '^OTEL_EXPORTER_OTLP_ENDPOINT=' .env   # 0 before you add it
printf 'OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318/v1/traces\n' >> .env
docker compose up -d bridge                    # the project the bridge already runs under
docker exec onprem-jarvis-bridge-1 env | grep '^OTEL_EXPORTER_OTLP_ENDPOINT='
```

On a host in the second row, use `deploy/bridge/.env`,
`docker compose -f deploy/bridge/compose.yaml up -d bridge` and
`bridge-bridge-1`.

Restart the bridge through the same compose path it was started with, or you
get the duplicate described above. The collector and Jaeger above were
started at the root, which is a different project from `bridge-bridge-1`;
that is harmless, because the bridge reaches the collector over loopback and
not by a Compose network name.

The `/v1/traces` path is required. `_install_tracing` in
`core/observability.py` passes the string straight to
`OTLPSpanExporter(endpoint=...)`, which does not append it.

## Check it works

Take one voice or text turn, then:

```bash
curl -fsS 'http://127.0.0.1:16686/api/services' | python3 -m json.tool
```

`onprem_jarvis.bridge` in that list means spans are arriving. Verified on
2026-11-29: the bridge registered within 30 s of a restart, with traces for
`SkillCatalog.refresh`, `HistoryApi.answer`, `GatewayClient.health` and the
`sweep` jobs, without any turn being taken. If the list is empty:

| Symptom | Cause | Fix |
| --- | --- | --- |
| Collector log says `connection refused` to 14317 | Jaeger not up yet | `docker compose --profile tracing up -d jaeger` |
| No collector log lines at all for a turn | The bridge never got the variable | `docker exec bridge-bridge-1 env \| grep OTEL` |
| `404` from the bridge's exporter | The path is missing | The endpoint needs `/v1/traces` |
| Services list has the bridge but no spans for the turn | The batch has not flushed | `batch.timeout` is 5 s; wait, then retry |

## Reading the UI

Loopback only, deliberately, like every other service here. From a laptop:

```bash
ssh -N -L 16686:127.0.0.1:16686 <relay-host>
```

Then open `http://127.0.0.1:16686`. Or front it with `tailscale serve`, the
same way the bridge is fronted.

A turn's trace joins to the logs you already read: the `trace_id` in every
`docker logs` line is the same ID the UI searches on. `bridge.turn.timeline`
carries the `correlation_id` that joins the bridge to the speech service
(`docs/design/design-speech-tracing.md`).

## What this does not do

**It will not catch a client-side fault.** A span exists only where something
creates one, and the browser creates none. The capture failure of 2026-11-29
would look exactly the same with this running: the bridge received 1170 bytes
and the transcript was 10 characters long. A browser fault shows up in
`bridge.client.*` log lines instead (`web/core/diagnostics.js`), and what the
microphone actually heard now comes with them as `peak` and `rms`
(`web/core/level.js`).

Traces answer "where did the time go". The client log answers "what did the
client see". They are different instruments.

## Storage is in memory

A restart of Jaeger loses every trace. That is deliberate: this is for reading
a fault that is happening now, and a trace store that outlives the fault
invites stale reads. The durable record is the bridge's JSON log.

`JAEGER_MAX_TRACES` caps what is kept (20000 by default). The collector's
`memory_limiter` caps the collector at 192 MiB, because it runs beside the
bridge and a backlog would otherwise become the bridge's problem.

## Turning it off

Remove the variable from the same env file you added it to above, and restart
the bridge through the same compose path it is running under:

```bash
docker compose --profile tracing down
sed -i '/^OTEL_EXPORTER_OTLP_ENDPOINT=/d' deploy/bridge/.env
docker compose -f deploy/bridge/compose.yaml up -d bridge
```

With the variable unset the bridge still builds spans and still writes
`trace_id` into every log line. It just drops the spans, which is where this
project was before.
