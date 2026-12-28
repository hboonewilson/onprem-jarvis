# Architecture review, module level (2026-10-16)

A review of onprem-jarvis as built. It covers branch `feat/context-tray`;
`main` is at `703256b` plus the 10 commits of the context-tray branch, not
yet merged. It walks the system from the outside in: runtime, packages,
then every module. It closes with speech-to-text and text-to-speech in
detail, and the findings.

The official reference stays `ARCHITECTURE.md` (where code goes and what may
import what) and `docs/design/design-client-protocol.md` (the wire contract).
This is a dated snapshot. Since then: protocol v9-v10 (persistent turns), the
agent seam and backend refactor, the shared client core in `web/core/`, and
bounded speech units. Section 6 marks what has been fixed.

## 1. Runtime

```mermaid
flowchart LR
    subgraph Phone["iPhone / laptop browser"]
        W["web/ (ES modules, no build)"]
    end
    subgraph GpuHost["GPU host: RTX 2060 SUPER 8 GB"]
        TS["tailscale serve (HTTPS)"]
        BR["onprem_jarvis.bridge (Docker, host network, :8080)"]
        SP["onprem_jarvis.speech (systemd user unit, :8090)"]
        WK["onprem_jarvis.speech_worker (child process, voice-models venv)"]
        GW["OpenClaw gateway (:18789)"]
        FS[("~/repos and Obsidian vault (read-only mounts)")]
        ST[("bridge-state volume: voice session key")]
    end
    W <-->|"WebSocket /ws, protocol v8"| TS --> BR
    BR -->|"HTTP: transcriptions, speech/segments"| SP
    SP <-->|"JSON lines on stdin/stdout"| WK
    BR <-->|"WebSocket: chat.send, skills.status"| GW
    BR --- FS
    BR --- ST
```

| Process | Runs as | Restart | Holds |
| --- | --- | --- | --- |
| `onprem_jarvis.bridge` | Docker container, host network, user 10001 | `docker compose -f deploy/bridge/compose.yaml up -d --build` | gateway connection, file trees and watcher, voice session key |
| `onprem_jarvis.speech` | systemd **user** unit, repo `.venv` (no torch) | `systemctl --user restart onprem-jarvis-speech` | the HTTP API; starts and supervises the worker |
| `onprem_jarvis.speech_worker` | child of speech, `~/voice_models/.venv` (torch) | restarted by its supervisor | Whisper + Qwen on the GPU, `~/voice_models/.gpu.lock` for life |
| OpenClaw gateway | systemd user unit (`openclaw-gateway`) | not ours; never upgraded | the agent, its sessions and memory |

### One voice turn

```mermaid
sequenceDiagram
    participant P as Phone (web)
    participant B as Bridge
    participant S as Speech
    participant G as Gateway (agent)
    P->>B: turn.begin {mode: voice, context}
    P->>B: audio.chunk x N (AAC from MediaRecorder)
    B->>S: POST /v1/audio/transcriptions
    S-->>B: text (~0.25 s warm)
    B->>P: transcript
    B->>G: chat.send(brief + $skills + paths + words)
    G-->>B: deltas, final
    B->>P: reply.delta..., reply.final
    B->>S: POST /v1/audio/speech/segments
    loop each spoken unit as it renders
        S-->>B: text + Ogg/Opus record
        B->>P: reply.segment, tts.chunk
    end
    B->>P: final audio frame, status idle
```

Measured stage times (`plan-turn-latency-part-2.md`; this week's
phone turns): transcription 0.2-0.3 s; agent first token 2-9 s (longer when
it reads a file or runs a tool); first spoken unit 3-5 s after the reply is
final, since 2026-10-16's unit ramp. Voice time-to-first-audio p50 was 8.1 s
before the ramp.

## 2. Packages and boundaries

```mermaid
flowchart LR
    web -->|"WebSocket"| bridge
    bridge --> protocol
    protocol --> core
    bridge -->|"HTTP"| speech
    speech --> core
    speech --> SWP["speech_worker.protocol<br/>stdlib only"]
    latency -->|"dev tooling: drives the<br/>bridge like a phone"| protocol
```

**Checked by script, 2026-10-16, against every `import` under `src/onprem_jarvis`:**

| Package | Imports (jarvis) | Rule |
| --- | --- | --- |
| `core` | none | ok |
| `protocol` | `core` | ok |
| `bridge` | `core`, `protocol` | ok: never `speech` |
| `speech` | `core`, `speech_worker.protocol` only | ok: never `protocol`, never `bridge` |
| `speech_worker` | its own modules | ok: no FastAPI or OTel in its interpreter |
| `latency` | `protocol` | ok, **not in `ARCHITECTURE.md`** (fixed with this review) |

The two load-bearing boundaries hold: the bridge reaches speech only over
HTTP, and speech knows nothing of browsers or turns.

## 3. Modules

The module-by-module tables of this review went stale with the backend
refactor and the client-core split. `ARCHITECTURE.md` and each package's
docstrings are current. Protocol versions at the time: v2 `client.log`; v3
segmented audio; v4 `reply.segment`; v5 `session.new`; v6 skills; v7 Files
tab; v8 `heartbeat`.

## 4. Speech in detail

Both models live in one CUDA process, the worker. It loads Qwen first, then
Whisper, as `combined_vram_benchmark.py` proved, in 2.8 s (6.9 s wall
including imports). That reserves 5.8 GB at start and about 6.7 GB after
long renders, of the card's 8 GB.

### 4.1 Speech to text: Whisper large-v3-turbo

| Aspect | As built |
| --- | --- |
| Model | Whisper large-v3-turbo, a local copy in `~/voice_models/models/whisper-large-v3-turbo`, loaded with transformers `AutoModelForSpeechSeq2Seq` |
| Precision | FP16, `attn_implementation="sdpa"`, CUDA device 0 |
| Pipeline | transformers `automatic-speech-recognition` pipeline; `language="en"`, `task="transcribe"` |
| Input | Whatever the browser recorded: iOS sends `audio/mp4` (AAC), others WebM/Opus. Decoded by the reference `decode_audio` (PyAV) to mono 16 kHz float32 |
| Speed | 0.22-0.26 s for a 2-3 s clip, warm |
| Cancel | Not mid-run; it is too short to matter |
| Known behaviour | Silence transcribes as "Thank you": the page will not start a turn with the mic muted, and abandons a stalled recording instead of sending it |

### 4.2 Text to speech: Qwen3-TTS 12 Hz 0.6B CustomVoice

| Aspect | As built |
| --- | --- |
| Model | `Qwen3-TTS-12Hz-0.6B-CustomVoice` via `qwen_tts.Qwen3TTSModel`, built-in speaker **Aiden** (Ryan also available), English |
| Instruction | "Speak clearly in a calm, friendly tone." |
| Precision | **FP32**, sdpa. FP16 gave invalid probabilities and a CUDA assert on Turing; BF16 is unsupported. A hardware constraint |
| Decoding | Greedy: `do_sample=False`, `subtalker_dosample=False`. Deterministic, so parity checks compare codes exactly |
| Shape | A *talker* emits codebook 0 at 12 frames per second of audio; for every frame a *code predictor* fills the other 15 codebooks; the codec turns the codes into a waveform (24 kHz) |
| Token budget | `min(1024, max(192, 2 x characters))` per unit, as the reference renderer; a unit using 90% of it is logged as a runaway (`capped`) |
| Predictor CUDA graph | The predictor's nested `generate()` was 68% of each frame's time, mostly launch overhead. It is replaced by one captured CUDA graph per batch size, replayed per frame. Its codes are identical to the original's, checked by parity script and GPU tests |
| Speed | About **0.61 s of rendering per second of speech** (measured 0.60-0.62 on 2026-10-16). Played at 1.25x, a second of speech lasts 0.8 s, so steady-state rendering stays ahead |
| Output | Each unit plus its pause is encoded by the reference `wav_to_opus`: mono 48 kHz, 32 kbps Ogg/Opus |
| Batching | Parity-checked (identical codes), but only 1.3-1.6x faster: parked (`plan-batched-synthesis.md`) |

### 4.3 From agent reply to sound

```mermaid
flowchart LR
    R["reply.final text"] --> TP["text_prep: strip Markdown, code, URLs; dates; cap 400 chars"]
    TP --> C["split_text: 700-char chunks"]
    C --> U["split_synthesis_units: sentences, commas past 220 chars"]
    U --> P["paused_units: 0.12 s after a unit, 0.45 s after a chunk"]
    P --> BU["bounded_units: first near 60 chars;<br/>later sized to queued audio, at most 80"]
    BU --> Q["Qwen renders a unit"]
    Q --> E["wav_to_opus per unit"]
    E --> H["HTTP record: text + Ogg"]
    H --> BB["bridge: reply.segment + tts.chunk frames"]
    BB --> PL["player: plays segment i when complete and i-1 ended, at 1.25x"]
```

`split_text`, `split_synthesis_units` and `wav_to_opus` are imported from the
reference scripts, unchanged. `paused_units` mirrors the renderer's pauses.
At the time of this review the unit step was `ramp_units` (first unit at most
100 characters, later ones at most 1.2× the queued audio), which cut the worst
short-then-long pause from 8.5 s to 0.57 s. `bounded_units` replaced it on
2026-10-18 (`speech-routing-layer3-2026-10-18.md`): a long first sentence now
starts in about 2.7 s, and the reproduced mid-reply gaps are gone.

### 4.4 Worker lifecycle and failure

- The GPU lock is held for the worker's whole life, so a Telegram cold job
  waits and times out instead of running the card out of memory.
- Requests are serialized by the supervisor. `cancel` stops synthesis at the
  next unit boundary and keeps the worker warm.
- A timeout or fatal CUDA error kills the worker; the next request restarts
  it. A non-fatal error (bad audio) keeps it.
- Text and audio go through files in `SPEECH_WORK_DIR`, never argv. Error
  details are exception type names, never messages.

## 5. Cross-cutting

- **Privacy:**
  - Tokens and secret-shaped strings are redacted on the way to the browser.
  - Logs carry counts and ids, never transcript, reply text, file names or
    skill names.
  - Browser diagnostics are allowlisted, short scalar fields only.
  - The Files tab lists names only; contents never leave the disk except
    when the agent reads them.
- **Access:**
  - Tailnet only, through `tailscale serve`.
  - `/ws` requires an allowed `Tailscale-User-Login` and a same-origin
    `Origin` (since relaxed by the opt-in `BRIDGE_ALLOWED_ORIGINS`).
- **Observability:** each turn logs one `bridge.turn.timeline` line with its
  stage boundaries; `onprem_jarvis.latency` turns them into p50/p90 tables.
- **Testing:**
  - Python: 814 tests at 99% coverage, plus ruff and `mypy --strict` on
    `src/`.
  - Web: 398 `node --test` cases and a headless smoke test against a stub
    bridge.
  - GPU tests: run with the speech service stopped.
- **Docs:** plans in `docs/plans/`, design decisions in `docs/design/`.

## 6. Findings

Status as of 2026-10-23.

| # | Finding | Status |
| --- | --- | --- |
| 1 | **GPU memory is nearly full.** The worker reserves 5.8 GB at load and about 6.7 GB after long units; two CUDA out-of-memory retries were logged on 2026-10-16. Recommendation: try `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True`, then measure; watch `reserved_mib` | **Open.** The setting is not in the repo. Bounded units lowered the per-unit peak |
| 2 | Files at the 300-line limit (`turn.py`, `api.py`, `messages.py`, `player.js`; `styles.css` over) | **Fixed** for Python (`turn_steps.py`, `protocol/codec.py`). `web/styles.css` is 409 lines, still over; `web/core/player.js` is 290 |
| 3 | **mypy is not clean on `tests/`**, though `pyproject` lists `tests` in mypy's `files`; the standard check runs `mypy src/` only | **Open.** 164 errors in 19 files (`mypy --strict tests`, 2026-10-23) |
| 4 | Docs drift (`ARCHITECTURE.md`, the speech design docs, `text_prep`'s docstring) | Fixed with this review |
| 5 | A turn in flight when the connection dies is lost | **Fixed** by persistent turns (protocol v9-v10): the bridge owns the turn and a returning page catches up |
| 6 | Voice session and tray are per bridge, shared by all tabs: End session in one tab moves every tab | Accepted for one user |
| 7 | The cold engine has drifted from resident (no segments, no unit sizing, no predictor graph) | Accepted: emergency fallback only, stated in `design-speech-synthesis-units.md` |
| 8 | The Files roots include all of `~/repos`; a non-dot secret file would be listed by name | Accepted; add names to `IGNORED_NAMES` if one turns up |
| 9 | Protocol bumps force a reload | **Fixed**: a page facing a newer bridge reloads itself once (`plan-version-handshake.md`) |
| 10 | Gateway token printed once in a session transcript (`docker compose config`) | Rotation by the user; not recorded |
