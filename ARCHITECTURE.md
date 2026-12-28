# ARCHITECTURE.md

Module map, layers, and allowed dependencies. `AGENTS.md` tells you *how* to
write code; this file tells you *where* it goes and *what may import what*.
`docs/onprem-jarvis/spec-v0-1.md` tells you what to build and why.

---

## 1. Runtime shape

Speech and its worker run on the **GPU host**. A bridge runs beside each
OpenClaw agent it drives: on the GPU host, and optionally on a second
**relay host** that reaches the GPU host's speech over the tailnet
(`docs/design/design-two-host-relay.md`). Host roles are defined in
`docs/design/design-host-role-names.md`. The single-host case:

```mermaid
flowchart LR
    subgraph Clients["Laptop and phone"]
        W["web page or<br/>Obsidian plug-in"]
    end
    subgraph GpuHost["GPU host"]
        BR["onprem_jarvis.bridge (Docker)<br/>serves web, orchestrates a turn,<br/>skills and file trees"]
        SP["onprem_jarvis.speech (systemd user unit)<br/>HTTP API"]
        WK["onprem_jarvis.speech_worker<br/>Whisper + Qwen resident"]
        G["OpenClaw Gateway<br/>127.0.0.1:18789"]
        FS[("~/repos, Obsidian vault<br/>read-only mounts")]
    end
    W <-->|"HTTPS + WebSocket (protocol v12)<br/>via tailscale serve"| BR
    BR -->|HTTP| SP
    SP <-->|"JSON lines, stdin/stdout"| WK
    BR <-->|WebSocket| G
    BR --- FS
```

`onprem_jarvis.speech` and `onprem_jarvis.bridge` are deployed separately and may be restarted
independently. They share a Python package but never import each other. The
speech service starts and supervises its worker, which runs under the
voice-models interpreter (it has torch; the repo venv does not).
The bridge drives the OpenClaw gateway by default; `AGENT_BACKEND` can swap
it for any OpenAI-compatible chat server, or an echo for testing.

The bridge keeps its state in `BRIDGE_STATE_DIR` (a named volume, so it
survives restarts): the current voice session key and the turn history
(`history.sqlite3`). It also holds the gateway connection and the Files tab's
trees, rescanned on change by a watcher.

---

## 2. Repository layout

```
AGENTS.md                      how to develop
ARCHITECTURE.md                this file
src/onprem_jarvis/
  core/
    observability.py           logging, tracing, metrics — configured ONLY here
    log_sink.py                the durable file handler observability.py installs
    correlation.py             the trace and span ids every log line carries
    env.py                     parse and validate environment variables
    startup.py                 the composition root's shared startup steps
    text_prep.py               split a reply into speakable units; speech and bridge both use it
    exceptions.py              base exception types
  protocol/                    the browser <-> bridge wire contract
  speech/                      the speech service (FastAPI + engines)
  speech_worker/               resident GPU worker, run by speech under the voice-models interpreter
  bridge/                      the bridge service (turn orchestration, context tray)
  latency/                     dev tooling: drives the bridge like a phone, reports stage times
web/                           browser client (plain HTML/JS, no build step): the page's shell
  core/                        the client core every shell shares: protocol, turn state, mic, playback
clients/obsidian/             the Obsidian plug-in: a TypeScript shell around web/core, bundled by esbuild
tests/unit/{core,protocol,speech,speech_worker,bridge,latency,web}/   mirrors src/onprem_jarvis/ and web/
tests/unit/deploy/             the deployment files and the documents that describe them
tests/browser/                 Playwright, test-only; every test skips with a reason when the browsers are absent
tests/worker_torch/            speech_worker's torch side; run under the voice-models interpreter
tests/fixtures/                shared audio and transcript fixtures
deploy/                        Dockerfiles, Compose, systemd units, runbooks
docs/design/                   one file per design decision
docs/plans/                    active, completed and parked plans
docs/onprem-jarvis/           spec, epic, reviews, findings
reference/voice_models/        proven speech scripts; the four in SHA256SUMS are byte-frozen
scripts/                       repo tooling
```

`reference/voice_models/` vendors the speech scripts that are proven on the
GPU host. **The four scripts listed in `SHA256SUMS` are immutable**:
`combined_vram_benchmark.py`, `render_longform_opus.py`, `transcribe_opus.py`
and `tts_to_opus.py` are byte-identical to what runs there, and
`sha256sum -c reference/voice_models/SHA256SUMS` is run as part of the speech
runbook. Editing or reformatting one — even to satisfy a linter — breaks that
check and destroys the only evidence that the port is faithful. Read them,
port from them, and leave the bytes alone.

Everything else in that directory is ordinary repository documentation:
`README.md` and `requirements-reference.txt` are not checksummed, are ours,
and are maintained like any other file here.

---

## 3. Layers and allowed dependencies

Dependencies flow strictly downward. No circular imports, enforced by review.

```mermaid
flowchart LR
    bridge --> protocol
    latency --> protocol
    protocol --> core
    speech --> core
    speech -->|"protocol.py only"| speech_worker
    bridge -.-> core
    latency -.-> core
```

Arrows are the allowed imports; dashed ones are direct imports of `core`. `speech_worker` imports nothing else in `onprem_jarvis`.

| Module | May import | May NOT import |
| --- | --- | --- |
| `core` | stdlib, OTel, and other `core` modules | `protocol`, `speech`, `speech_worker`, `bridge`, `latency` |
| `protocol` | `core`, stdlib, pydantic | `speech`, `bridge` |
| `speech` | `core`, stdlib, OTel, pydantic, FastAPI, `speech_worker.protocol` | `bridge`, `protocol` |
| `speech_worker` | stdlib; torch only in `models.py`, `predictor.py` and `__main__.py` | every other `onprem_jarvis` module (they import FastAPI or OTel, absent from its interpreter) |
| `bridge` | `core`, `protocol`, stdlib, OTel, pydantic, websockets, httpx, watchfiles, jsonpatch | `speech` |
| `latency` | `core`, `protocol`, stdlib | `speech`, `bridge` (it talks to the bridge as a browser does) |
| `web` | nothing (no bundler, no npm) | — |

Two consequences worth stating plainly:

- **`bridge` must not import `speech`.** It talks to it over HTTP, often on
  another machine. Importing it would silently couple two separately deployed
  processes.
- **`speech` must not import `protocol`.** The speech service speaks its own
  OpenAI-shaped HTTP API and knows nothing about browsers, turns or WebSockets.
  That boundary is what allows any compatible backend to replace it.

---

## 4. The GPU is a single shared resource

The reference host has one RTX 2060 SUPER, 8 GB, and it is **shared** with the
host's other GPU jobs. Whisper and Qwen stay resident anyway: see
`docs/design/design-speech-resident-worker.md`. The worker reserves about
5.8 GB at load and up to about 6.7 GB after long renders, so headroom is small.

**What residency costs the other jobs.** The worker takes
`~/voice_models/.gpu.lock` before loading and holds it until it exits, so
while the speech service runs, the host's other GPU jobs wait on that lock and
time out cleanly rather than meeting an out-of-memory error. That was accepted
on 2026-10-15, when nothing else was competing for the card. It is a trade,
not a free choice, and a host with a second steady GPU workload has to revisit
it.

An earlier version of this section said "nothing else competing for it", two
bullets above a rule that exists only because other jobs do compete. The lock
is the proof that they do.

- `onprem_jarvis.speech` is the **only** module permitted to touch the GPU, through its
  worker (`onprem_jarvis.speech_worker`), which it starts and supervises.
- GPU work must hold the existing cross-process lock at
  `~/voice_models/.gpu.lock` — not a new lock file beside the
  service. A second lock file does not serialize against the host's other GPU
  jobs, and on an 8 GB card that collision is an out-of-memory error, not a
  slowdown.
  The resident worker holds it for its whole life; the cold-start fallback
  (`SPEECH_ENGINE=cold`) takes it per request.
- Qwen must run FP32 with sampling and subtalker sampling disabled. FP16 is
  numerically unstable on Turing and BF16 is unsupported. This is a hardware
  constraint, not a preference.

---

## 5. Python toolchain, and the one exception

`AGENTS.md` section 7 applies to everything under `src/` and `tests/`:
`ruff`, `mypy --strict`, `pytest` with ≥90% coverage. The gate is the
whole-tree total; per module is the standard, not a check. The 300-line
file limit applies to `src/` and is held by
`tests/unit/test_file_sizes.py`; test files are exempt.

**The worker's torch side** (`speech_worker/models.py`, `predictor.py`,
`__main__.py`) cannot import in the project venv, which has no torch, so it is
excluded from mypy and coverage there. Its tests live in `tests/worker_torch/`
(skipped in the project venv) and run under the voice-models interpreter,
which has pytest for this:
`cd ~/voice_models && .venv/bin/python -m pytest <repo>/tests/worker_torch`.

**`web/` is exempt**, because it is browser JavaScript with no build step. It is
instead held to:

- No framework, no bundler, no npm dependencies. Plain ES modules.
- One concern per file. The spec's five (`transport.js`, `mic.js`,
  `player.js`, `state.js`, `views.js`) have grown into 37: ten in the page's
  shell and 27 in the core. `web/README.md` and `web/core/README.md` list them.
- **Two layers.** `web/core/` is the client core: everything a client does
  except drawing it, with no DOM, `window` or `location` access except through
  injected dependencies, and one public API (`core/index.js`). `web/` itself is
  the page's shell: views, the page's lifecycle and the wiring. The core never
  imports from the shell. Any other client (an editor plug-in) is another shell
  over the same core (`web/core/README.md`).
- Behavior that can be tested without a browser (frame parsing, sequencing,
  state transitions) is pure and exported, with tests under
  `tests/unit/web/` (the core's in `tests/unit/web/core/`) run by `node --test`.
- Anything needing real microphone or speaker hardware is verified manually and
  recorded in the slice's exit test, not faked into a passing suite.

If that exemption ever starts hiding bugs, the fix is a test runner, not
loosening the Python rules.
