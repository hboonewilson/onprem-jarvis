# Runbook: a bridge log that survives a rebuild

**The trap, first.** The bridge's log is `docker logs`, and `docker logs`
lives inside the container:

```console
$ docker inspect bridge-bridge-1 --format '{{json .HostConfig.LogConfig}}'
{"Type":"json-file","Config":{}}
```

So `docker compose up -d --build` **deletes it**. On 2026-11-29 a rebuild
erased 13 days of real phone turns in the middle of the investigation into
the iOS capture fault. That log was the only record of when the fault began,
and losing it cost a day. Do not rebuild a bridge whose log you still need
until this is turned on. Until then, extract first:

```bash
docker logs bridge-bridge-1 > ~/bridge-$(date +%F).log 2>&1
```

A Docker logging driver does not fix this on its own: `json-file` rotates by
**size** (`max-size`, `max-file`) and has no notion of days, and its file
still sits under `/var/lib/docker/containers/<id>/`. So the bridge writes a
second copy of the same JSON lines to a host directory, and `logrotate`
prunes it.

```mermaid
flowchart LR
  B["bridge (container)"] -->|stderr, unchanged| D["docker logs<br/>dies with the container"]
  B -->|"LOG_FILE<br/>WatchedFileHandler"| F[("BRIDGE_LOG_DIR/bridge.log<br/>on the host")]
  LR["logrotate.d/onprem-jarvis-bridge"] -->|"rename, daily (nocreate)"| F
  LR --> A[("bridge.log-YYYYMMDD.gz<br/>90 kept")]
```

Nothing about `docker logs` changes. The file is additional.

## Who owns rotation

**logrotate does, on the host. Python never rotates.** The bridge writes
through `logging.handlers.WatchedFileHandler`, which stats the path before
each record and reopens it when the inode changes, and reopening a path with
nothing at it creates the file. So:

- the snippet does **not** use `copytruncate`, which loses every line
  written between the copy and the truncate and copies the whole file on
  every rotation;
- it uses `nocreate`: logrotate renames the file and stops, and the bridge
  creates the replacement on its next record, as its own user. logrotate
  cannot do that — a file it creates belongs to root, and it cannot be told
  the container's uid either: 3.22 answers `create 0640 10001 999` with
  `unknown user '10001'`, because that uid is not a user on the host;
- so the new file takes its mode from the bridge's umask, and the `0750`
  directory is what keeps the log private;
- `delaycompress` is set, because the bridge only notices the rename on its
  *next* record and is still appending to the rotated file until then;
- there is no `TimedRotatingFileHandler`. Two rotators renaming one path see
  each other's work as a missing file, and a handler's schedule resets every
  time the container restarts.

## Turn it on

Three steps, on the host that runs the bridge. Nothing here restarts a
container until step 3, which you choose when to run.

**1. Make the directory, owned by the user the bridge runs as.** Docker
creates a missing bind source as `root`, and the bridge would then fail to
open its log. The default is the image's own user, `10001:999`; if this
host sets `BRIDGE_USER`, use those numbers instead.

```bash
sudo install -d -o 10001 -g 999 -m 0750 /var/log/onprem-jarvis
stat -c '%U:%G %a %n' /var/log/onprem-jarvis
```

**2. Install the retention snippet.** Edit the path inside it first if
`BRIDGE_LOG_DIR` is not `/var/log/onprem-jarvis`; logrotate takes no
variables.

```bash
sudo install -m 0644 deploy/logging/onprem-jarvis-bridge.logrotate \
    /etc/logrotate.d/onprem-jarvis-bridge
sudo logrotate --debug /etc/logrotate.d/onprem-jarvis-bridge   # parses, changes nothing
```

`--debug` implies `--dry-run`. It prints `considering log ...` and, for a
file that is not yet a day old, `log does not need rotating`. A parse error
names the line: this is where `create 0640 10001 999` was found to be
impossible (`unknown user '10001'`), which is why the snippet says
`nocreate`.

**3. Point the bridge at it, and restart it the same way it was started.**

`BRIDGE_LOG_DIR` is substituted into `compose.yaml` to build the bind mount,
and Compose substitutes from the `.env` **beside the compose file you pass**
(`deploy/bridge/RUNBOOK.md` §0). So the line goes in that file, not
necessarily the root one, and the restart uses that same path.

A bridge running as `onprem-jarvis-bridge-1` was started from the root:

```bash
printf 'BRIDGE_LOG_DIR=/var/log/onprem-jarvis\n' >> .env
docker compose up -d bridge
```

A bridge running as `bridge-bridge-1` was started from `deploy/bridge/`:

```bash
printf 'BRIDGE_LOG_DIR=/var/log/onprem-jarvis\n' >> deploy/bridge/.env
docker compose -f deploy/bridge/compose.yaml up -d bridge
```

`docker ps --format '{{.Names}}' | grep bridge` says which you have. Getting
this wrong fails in two quiet ways: the wrong `.env` leaves `LOG_FILE` empty
and no file is ever written, and the wrong compose path starts a *second*
bridge that fights the first for `BRIDGE_PORT`
(`deploy/tracing/RUNBOOK.md` has that story). **This restart is the last one
that loses history**: extract `docker logs` first, as above.

## Check it works

```bash
docker exec bridge-bridge-1 env | grep '^LOG_FILE='
docker logs bridge-bridge-1 2>&1 | grep bridge.log.file.enabled
sudo tail -n 2 /var/log/onprem-jarvis/bridge.log
```

`bridge.log.file.enabled` carries the path it opened. Take one turn, then
confirm the file grew. Then prove the point of the whole exercise:

```bash
wc -l /var/log/onprem-jarvis/bridge.log
docker compose up -d --force-recreate bridge    # or the -f form, per step 3
wc -l /var/log/onprem-jarvis/bridge.log    # same lines, plus the new startup
```

## When it goes wrong

| Symptom | Cause | Fix |
| --- | --- | --- |
| The bridge exits 2 with `bridge.config.invalid` naming `LOG_FILE` | The path is relative, is a directory, or its directory does not exist — usually the bind mount is missing because `BRIDGE_LOG_DIR` was set after the container was created | Recreate the container so the mount exists |
| The bridge dies at startup with `PermissionError` on the log path | The host directory is owned by root, or by a different uid than the bridge runs as | Step 1, with this host's `BRIDGE_USER` numbers |
| `docker logs` works, the file does not grow | `LOG_FILE` is empty, so `BRIDGE_LOG_DIR` was unset when the container was created | Set it and recreate |
| The file stops growing after a rotation | Something added `create` back to the snippet, so the replacement file belongs to root | Use `nocreate` and let the bridge make its own file |
| Nothing is ever compressed or deleted | logrotate's timer is not running on this host | `systemctl status logrotate.timer` |

## What it does not do

- **It is the bridge's log only.** The speech service runs as a systemd user
  unit, so journald already keeps its log across restarts. `configure` in
  `core/observability.py` accepts the same `log_file` setting if that ever
  changes.
- **It is not a trace store.** Spans go to the collector
  (`deploy/tracing/RUNBOOK.md`), which keeps them in memory and loses them on
  restart by design. This file is the durable half.
- **It holds no secrets** — the formatter writes the same fields as the
  stream, and `AGENTS.md` §5 forbids secrets and PII in both. But it is now a
  90-day record of when this machine was used, readable by anyone who can
  read `/var/log/onprem-jarvis`, which is why the directory is `0750`.

## Storage

Measured on the relay host on 2026-11-30: 1046 lines and 276 KB over 30
hours of ordinary use, so about **220 KB/day** at 264 bytes a line. Client
telemetry (`docs/plans/active/plan-client-diagnostics.md`) will raise that;
allow 10x, i.e. about 2 MB/day.

JSON lines with repeated keys compress about 10:1, so 90 days is roughly
`89 × 2 MB ÷ 10 + 2 MB ≈ 20 MB`, and about 180 MB in the worst case where
compression is skipped. Both fit the low-hundreds-of-MB budget. A tighter
cap, if it is ever wanted, is `maxsize 50M` added to the snippet, which
rotates early when a day is unusually loud.
