# Plan: a bridge log that outlives the container

Status: **done** (2026-11-30); moved here 2026-12-01. All five slices shipped
and the operator steps have been run on the development host. They are still
pending on the relay host and the GPU host, which cannot be checked from here;
`deploy/logging/RUNBOOK.md` is what an operator runs there.
Parent: [[plan-client-diagnostics]].
Caused by the data loss in `docs/tech-debt.md` (2026-11-29).

## Why

The bridge's only durable record is `docker logs`. Its log configuration is
empty:

```console
$ docker inspect bridge-bridge-1 --format '{{json .HostConfig.LogConfig}}'
{"Type":"json-file","Config":{}}
```

Neither compose file sets a `logging:` key, so two things are true:

- the log grows with no limit;
- the log is **deleted when the container is recreated**, because the
  `json-file` driver keeps it under the container's own directory in
  `/var/lib/docker/containers/<id>/`.

On 2026-11-29 a `docker compose up -d --build` erased 13 days of real phone
turns in the middle of the investigation into the capture fault. That was the
only record of when the fault began, and losing it cost a day.

`plan-client-diagnostics` slice 4 adds client telemetry (taps from the page
and from the plug-in), which multiplies the log's value and its size. So the
log has to be durable before more is written to it.

A Docker logging driver cannot be the answer on its own: `json-file` rotates
by **size** (`max-size`, `max-file`) and knows nothing about days, and its
file still lives under the container. Retention here is 90 days by time.

## Goal

The bridge writes its structured JSON log to a file on the host, which
survives `up -d --build`, `docker rm` and an image rebuild, and which is
pruned after 90 days. No new service, no new container, stdlib only.

## Shape

```mermaid
flowchart LR
  B["bridge (container)<br/>uid ${BRIDGE_USER}"] -->|stderr, unchanged| D["docker logs"]
  B -->|"WatchedFileHandler<br/>LOG_FILE"| F[("/var/log/onprem-jarvis/bridge.log<br/>bind mount from BRIDGE_LOG_DIR")]
  LR["logrotate.d/onprem-jarvis-bridge<br/>daily, rotate 90, compress"] -->|"rename + create"| F
  LR --> A[("bridge.log-YYYYMMDD.gz<br/>90 days")]
```

Stdout and stderr are untouched: `docker logs` keeps working exactly as it
did, and the file is **additional**. One sink failing must not take the other
down with it.

## Decisions

### logrotate owns rotation, not Python

Two candidates can rotate the file, and exactly one must:

| Owner | How | Why not |
| --- | --- | --- |
| `TimedRotatingFileHandler` | the process renames the file itself | It cannot express 90 days of *calendar* retention without also owning compression, and it fights logrotate: both rename the same path, so a rotation by one is seen by the other as a missing file. It also rotates from the container's clock and dies with the container, so a restart resets its schedule. |
| **logrotate (chosen)** | the host renames the file daily and compresses | Already installed on both hosts, already the thing that prunes everything else there, understands days and `rotate 90` directly, and runs whether the container is up or not. |

So Python never rotates. It holds one open file and reopens it when the
inode under its path changes, which is what `logging.handlers.WatchedFileHandler`
is for.

### `WatchedFileHandler` + `nocreate`, not `copytruncate`

With logrotate's default `create` behaviour, the live file is renamed and a
fresh one is created in its place. A plain `FileHandler` would keep writing
into the renamed (now rotated) file forever, which is why `copytruncate`
exists. But `copytruncate` loses every line written between the copy and the
truncate, and it copies the whole file on every rotation.

`WatchedFileHandler` removes the reason to use `copytruncate` at all: it
stats the path before each record and reopens when the device/inode changed,
and reopening a path with nothing at it creates the file. So:

- logrotate renames and stops: **`nocreate`**. The replacement file is made
  by the bridge, as the bridge's own user. logrotate cannot do that itself —
  a file it creates belongs to root, which uid 10001 cannot write, and it
  cannot be told that uid either: logrotate 3.22 answers
  `create 0640 10001 999` with `unknown user '10001'`, because the
  container's user is not a user on the host. **Measured, not assumed**: the
  first version of this snippet used `create` and `logrotate --debug`
  rejected it;
- the replacement therefore takes its mode from the bridge's umask. The
  `0750` directory is what keeps the log private;
- `delaycompress` is set, because the bridge only notices the rename on its
  *next* record. Until then it is still appending to the rotated file, and
  compressing it in the same run would discard those lines.

Verified end to end on 2026-11-30 outside the container: `logrotate --force`
renamed `bridge.log` to `bridge.log-20261130` and created nothing; the next
record through the handler recreated `bridge.log` and the rotated day was
left intact.

### One operator knob

`BRIDGE_LOG_DIR` on the host. Setting it both mounts the directory and turns
the sink on (`LOG_FILE: ${BRIDGE_LOG_DIR:+/var/log/onprem-jarvis/bridge.log}`);
leaving it unset keeps today's behaviour exactly. The file sink is therefore
off for the demo quickstart and for anyone who has not made the directory,
which matters because Docker creates a missing bind source as `root`-owned
and the container could not write into it.

## Slices

| # | Slice | State |
| --- | --- | --- |
| 1 | `core/log_sink.py`: `LOG_FILE` parsed into `LogFileSettings` at the boundary, `WatchedFileHandler` built from it | Done 2026-11-30 |
| 2 | `configure(..., log_file=...)` installs the second handler; stderr unchanged | Done 2026-11-30 |
| 3 | The bridge and the speech service pass it from their environment | Done 2026-11-30 |
| 4 | `compose.yaml`: the bind mount and `LOG_FILE`; `.env.example` documents `BRIDGE_LOG_DIR` | Done 2026-11-30 |
| 5 | `deploy/logging/`: the logrotate snippet and the runbook | Done 2026-11-30 |

## Decision log

- **Time-based retention cannot come from the Docker driver.** `json-file`
  has `max-size` and `max-file` only. Checked before choosing a file sink.
- **The sink is in `core`, not in the bridge.** The speech service has the
  same problem and the same `configure` call, so the setting belongs where
  logging is already configured once (AGENTS.md §5).
- **A failed file sink does not stop the service.** It raises `ConfigError`
  only for a configuration mistake the operator can fix (a relative path, a
  missing directory). That is a startup-time, fail-loudly check, not a
  per-record one.
- **`tests/unit/deploy/test_compose_profiles.py`'s `INTERPOLATION` regex does
  not match the `${NAME:+value}` form**, only `${NAME}` and `${NAME:-default}`.
  `BRIDGE_LOG_DIR` is caught by the documentation check anyway, because the
  volume mount uses it in the `:-` form as well, so the regex was left alone
  (`AGENTS.md` §6). A variable used *only* in the alternate-value form would
  escape that check, and `docs/tech-debt.md` now carries that row.

## Closing note, 2026-12-01

Moved from `active/` to `completed/`. Nothing in the plan is left to build:
slices 1-5 all shipped on 2026-11-30, `src/onprem_jarvis/core/log_sink.py`,
`deploy/logging/` and the `BRIDGE_LOG_DIR` knob in `compose.yaml` are all in
the tree, and `tests/unit/core/test_log_sink.py` and
`tests/unit/deploy/test_log_retention.py` hold them.

Verified on the development host on 2026-12-01: the bridge container runs with
`LOG_FILE=/var/log/onprem-jarvis/bridge.log`, the directory is bind-mounted and
`0750`, and the logrotate snippet is installed in `/etc/logrotate.d/`.

What remains is operator work on two other hosts, not plan work, and it is
written down where an operator will look for it (`deploy/logging/RUNBOOK.md`).
A plan kept open for a step that runs on a machine this repository cannot see
would read as unfinished code to the next agent, which is the failure the
status lines exist to prevent.
