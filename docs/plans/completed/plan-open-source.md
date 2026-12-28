# Plan: prepare for open source

Status: **done, 2026-12-28.** All ten slices are shipped. The public
repository is `github.com/<owner>/onprem-jarvis`, 566 files in a history
that begins at the publish and carries nothing of this one. The procedure was
a runbook beside this plan, withheld from the publish because it lists the
paths that must not ship (`tests/unit/publish_set.py`); it is the one file in
`publish_set.WITHHELD` and it stayed behind. All five decisions were made and
the name is **onprem-jarvis**; decision 2 was revised on 2026-12-01.

The 2026-11-04 status line said slices 3, 5, 7 and 9 were "being built in
parallel on `feat/open-source-prep`", which contradicted this file's own slice
table two sections below it and would have sent the next agent to redo five
finished slices. That branch is fully merged into `main` (0 commits ahead on
2026-12-01) and can be deleted.

## Goal

Someone with Tailscale and no knowledge of this project can clone the public
repo, run it within **10 minutes**, and swap in their own agent, speech models
and machines. Nothing in the public repo, **including its git history**,
identifies the author's network, machines or accounts.

User direction, 2026-10-19: the design is overfit to one person's setup; make
it modular and plug-and-play. Assume users already have Tailscale.

## Where it stands

### Sensitive information (scanned 2026-10-19)

- **No secrets in the history.** Every token-shaped string is a test fixture
  or the `changeme` placeholder in `deploy/bridge/bridge.env.example`. No
  `.env`, database, recording or `runs/` file was ever committed.
- **Identifying details throughout the history:** three machine names (the
  GPU host, the relay host, and the relay bridge's display name), the tailnet
  name in `*.ts.net` URLs, `/home/<user>` paths, the GitHub handle, the vault
  path, and commit metadata (personal email, a hostname-derived author, one
  `Your Name <you@example.com>` commit). The literal values live in
  `tests/denylist-local.txt`, which is gitignored.
  Scrubbing the current tree is not enough (decision 1).
- **Local hygiene:** `.env.bak-*` files at the repo root and in
  `deploy/bridge/` held real tokens on the scanned checkout (none on the Pi's,
  2026-10-23). They are gitignored; delete them before any publish work.
  `runscripts.sh` was a personal scratch script and is deleted.
  **Correction, 2026-12-01:** this also said `scripts/sync-docs.sh` was
  deleted. It exists and is tracked, in a generic form: the destination comes
  from `JARVIS_VAULT_DOCS` and from nowhere else, so no personal path is in
  it, and `AGENTS.md` points readers at it. It is publishable as it stands.
  Nothing was wrong except this sentence.

### Coupling

| Seam | Now | Needed |
| --- | --- | --- |
| **Agent** | Done: the `AgentBackend` port (`bridge/agent.py`), chosen by `AGENT_BACKEND` (`openclaw`, `openai`, `echo`) | Hermes Agent (slice 2b) |
| **Context** | Backends declare skills and files; OpenClaw's `$name` and prefixing live in its adapter. The page still shows every tab | The page hides tabs a backend does not support (slice 4) |
| **Speech client** | Sends `text`, not `input`/`model`; needs `/segments` for early playback; the page plays Ogg only | An OpenAI-compatible mode (slice 3) |
| **Speech service** | Whisper and Qwen on CUDA, a hand-built `~/voice_models` venv, vendored `reference/` scripts, a GPU lock shared with Telegram jobs | An optional, documented GPU backend (slice 6) |
| **Setup** | A systemd user unit, compose with two folder slots, runbooks for three named machines | One compose file with profiles, runbooks named for host roles (slice 5) |

What "OpenAI-compatible" means for each backend, and how the agent side was
built: `docs/onprem-jarvis/guide-openai-compatible.md`.

## Decisions

- **(1) History:** a fresh public repo whose first commit is the scrubbed
  tree; this repo stays private as the archive.
- **(2) Docs: revised 2026-12-01 (user). Almost everything is published.**
  The whole tracked tree ships except one file: the publish runbook, which
  lists the paths that must not ship. `tests/unit/publish_set.py` is the
  single definition and `tests/unit/test_publish_set.py` holds the tree to it.
  `reference/voice_models/` is published, because the GPU engine imports it at
  runtime (decision 6).
  **What this replaced, and why.** As first written on 2026-10-19 this decision
  withheld plans, findings, user tests, dated reports and the per-machine setup
  runbooks. Measured on 2026-12-01, that rule left **143 references in 114
  published files pointing at 28 documents the public tree would not hold**,
  because source comments cite the plans that produced them. Publishing only
  `completed/` left 72; publishing all plans but withholding the dated reports
  left 25; the chosen rule leaves 1, which was reworded. Every withheld
  candidate was read first, and all of them pass the denylist gate, which
  scans the whole tracked tree. The cost, weighed and accepted: a stranger
  reads the whole decision history, wrong theories and corrections included.
  The three `deploy/*-SETUP.md` runbooks ship, which settles the disagreement
  with slice 8 — slice 8 renamed them to host roles so that they would be
  generic, and they are.
- **(3) Name:** **`onprem-jarvis`** (user, 2026-11-04). "Jarvis" alone collides
  with the PyPI `jarvis` package and many projects; the prefix says what is
  actually distinctive about it. The rename ran as a single mechanical pass
  *after* the feature work merged -- done first it would have conflicted with
  every other change in flight. See the decision log for what did not move.
- **(4) License:** MIT, per the epic.
- **(5) First-release backends:** OpenClaw, OpenAI-compatible agent, Hermes
  Agent, OpenAI-compatible speech, and the GPU Qwen/Whisper service; echo and
  the stub for the demo.
  Slice 6 is confirmed in version 1 (user, 2026-11-19): "we need slice 6".
  **Hermes (2b) ships as documentation only** (user, 2026-11-23): it serves
  an OpenAI-compatible API of its own, so it is a row in
  `guide-openai-compatible.md` §6 and no code. Marked there as unrun by us.
  **No hosted-voice client of our own in version 1** (user, 2026-11-23):
  "if open ai works for tts stt that's fine for v1". So a reader with no GPU
  uses `SPEECH_CLIENT=openai` against OpenAI's own speech routes, or any
  other server that serves them. ElevenLabs was asked about and is not in
  scope: its API is `/v1/text-to-speech/{voice_id}`, not the two OpenAI
  routes, so it needs either a gateway in front or a client of its own. See
  the decision log.
- **(6) `reference/voice_models/` is published** (user, 2026-11-20, after a
  wrong first answer on 2026-11-19). The author wrote the four frozen
  scripts, so MIT covers them and nothing obliged us to hold them back.
  More to the point, they are **not only evidence**: the default resident
  worker imports them at runtime --
  `speech_worker/__main__.py` puts its working directory
  (`~/voice_models/`) on `sys.path` and imports `gpu_lock` and
  `decode_audio` from `transcribe_opus.py`, `MODEL` and `wav_to_opus` from
  `tts_to_opus.py`, and `split_text` and `split_synthesis_units` from
  `render_longform_opus.py` (`docs/design/design-speech-resident-worker.md`,
  "reuse, not copy"). A public tree without them cannot start the GPU
  engine, so slice 6 could not pass its own exit test. The slice 6 install
  document therefore tells the reader to copy all four into their
  voice-models directory, and `SHA256SUMS` stays the check that the copy
  is faithful. Third-party licences a slice 6 user needs, which we ship
  none of: `docs/onprem-jarvis/guide-gpu-speech-licenses.md`.

## Slices

Each slice ends demoable and passes the full checks.

| # | Slice | Exit test | State |
| --- | --- | --- | --- |
| 0 | **Cleanup:** split `messages.py`/`turn.py`, `past.css`, prune tech debt | Full checks green | Done |
| 1 | **Agent seam:** `AgentBackend` with declared capabilities; OpenClaw as an adapter; `AGENT_BACKEND`; an echo backend | The existing deployment unchanged on OpenClaw; the bridge runs end to end on `echo` with no gateway | Done 2026-10-20 |
| 2 | **OpenAI-compatible agent:** streaming chat completions, memory kept by the bridge, the brief prompt as a system message | A voice turn against a local Ollama model | Done 2026-10-21 |
| 2b | **Hermes Agent** (Nous Research): its own API server is OpenAI-compatible, so it is a configuration of slice 2 | A voice turn against a local Hermes Agent | Documented 2026-11-23, unrun; no code expected |
| 3 | **Speech client modes:** `jarvis` (segments) or `openai` (bridge-side sentence splitting and trim, `model`/`input`/`response_format=opus`); `none` means text only | The same turn against Speaches on CPU and the GPU service, with captions and early playback in both | Done 2026-11-04 |
| 4 | **Context as capabilities:** the page hides Skills and Files when the backend lacks them | On echo/Ollama no Skills tab; OpenClaw unchanged | Done 2026-11-04 |
| 5 | **Quickstart:** `docker compose --profile demo up` (echo + stub speech) and `--profile local` (Ollama + Speaches), with `tailscale serve`; a README "10 minutes" path | A fresh VM with only Docker + Tailscale reaches a spoken reply in ≤10 min, timed | Done 2026-11-04 |
| 6 | **GPU speech as an optional backend:** a documented install, an optional GPU lock, `reference/` resolved by decision 6 -- published, because the worker imports it; licences named in `guide-gpu-speech-licenses.md` | Install on a clean CUDA box from the docs alone | Done 2026-11-25: `deploy/speech/GPU-INSTALL.md` run from step 1 to its exit test on the GPU host, as a second install in an empty directory; all eight boxes true, peak 6,360 MiB, 0.63-0.66 s of rendering per second of audio |
| 7 | **Security before exposure**, from the 2026-11-04 security review (kept outside the repo): #1 loopback identity forgery, #6 fail-open speech auth, #2-#4 size limits, #10 CSP/framing | Each finding has a regression test or is recorded as accepted | Done 2026-11-04 |
| 8 | **De-personalize the tree:** machine names become roles (`docs/design/design-host-role-names.md`); remove tailnet URLs, home paths, the vault path, personal docs, `reference/voice-agent-mockup-claude.html`, `scripts/sync-docs.sh` and `runscripts.sh`; a denylist test | The denylist test passes in CI | Done 2026-11-04; the gate passes |
| 9 | **Publish:** LICENSE, CONTRIBUTING, SECURITY.md, GitHub Actions CI, a fresh repo; gitleaks plus the denylist over the published history | A clean scan; a stranger's clone passes slice 5's test | Scaffolding done 2026-11-04; publish pending |

Slices 7 and 8 can run in parallel with 2b-6.

## Clients

**The bridge and its protocol are the product; front ends are thin clients**
(user, 2026-10-19). Notes are plain Markdown, and "chat about this file"
needs only a path and a menu hook, so porting means a new shell, not a
rewrite.

| Plan | State |
| --- | --- |
| [[plan-shared-client]]: the client core in `web/core/` | Done |
| [[plan-obsidian-plugin]]: every app feature inside Obsidian | Slices 0-4 merged |
| [[plan-markdown-workspace]]: read and chat over notes in our own web app | Parked |

## Not in scope

- Multi-user tenancy. The allowlist stays admission only.
- Auth other than Tailscale. A localhost dev bypass only if slice 5's timed
  test shows the tailnet step is the blocker.
- A hosted relay (`epic-voice-relay.md` still has it as an open question).

## Decision log

- 2026-11-25: **Slice 6 is Done: the install document was run from nothing.**
  The 2026-11-24 run of the GPU host runbook reused the October
  `~/voice_models`, so it proved the service and left the document untested.
  This run built a second install in an empty directory, following
  `deploy/speech/GPU-INSTALL.md` literally, with the working service stopped
  for the duration. Every command in steps 1 to 4 worked as written, and all
  eight exit-test boxes were true: the benchmark peaked at 6,360 MiB, the
  reference card's own figure, and synthesis through the service ran at
  0.63-0.66 s per second of audio against the 0.62 expected.
  **Two qualifications.** "Audible" was judged by the transcription that
  followed, since the run had no ears. And the host is not a clean box: the
  driver, `uv`, Python 3.12 and FFmpeg were already there, so the
  requirements table was met, not exercised.
  **The document was wrong in one place and silent in four**, all now
  corrected in it. Step 5 said to put `SPEECH_VOICE_MODELS_DIR` in `.env`
  and then run the service in the foreground, but only the systemd unit
  reads `.env`; a reader with an install outside `$HOME/voice_models` would
  have met a 503. It did not say which `.venv` the service command means,
  that a second install must not touch `.env` or the user unit, that `uv`
  warns `av==18.1.0` is yanked, or what the scripts print besides the two
  messages it named. The pin stays: 18.1.0 is what was measured, and
  nothing newer has been run. The eight pins also leave every transitive
  dependency free, and dozens differed from October's with no effect on the
  exit test; that is recorded in the document, not fixed.
  The plan stays in `active/`: slice 2b is documented and unrun, and slice 9
  has not published.

- 2026-11-23: **Slice 6 is finished to the edge of the GPU host.** The
  install document now carries its own exit test, as a checklist of the eight
  states that have to be true, each naming the step it comes from. The three
  facts that could not be read off this machine were read off their sources
  instead: `openai/whisper-large-v3-turbo` (MIT) and
  `Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice` (Apache-2.0) both resolve, and
  `hf download --local-dir` is current in the `huggingface_hub`
  documentation. The version number that was guessed for the older
  `huggingface-cli` name is gone; the sentence now says "older releases",
  which is true without being invented.
  **What remains is a run, not a decision**: one clean CUDA box, the eight
  checkboxes, and this card's own peak VRAM and timings written back. That
  is the GPU host's work. The dev machine is a dev machine, and a slice is
  not marked Done on a test nobody ran.

- 2026-11-23: **Hermes (2b) is documentation, and the linear-time budget was
  measuring the machine.** Hermes Agent runs its own OpenAI-compatible API
  server, so slice 2b needs `AGENT_BACKEND=openai` and a URL, and the plan's
  "first find out what it exposes" is answered. The guide's row says plainly
  that we have not run it, which is the honest form of shipping it.
  Separately, `test_prepare_adversarial_long_input_finishes_in_linear_time`
  failed on the dev machine at 0.39 s against a 0.25 s budget, while prose
  took 0.045 s. The guard is right -- `prepare_for_speech` runs its regexes
  on the event loop -- but the budget sat too near the real cost, so it
  reported the machine. Raised to 3.0 s: catastrophic backtracking on 64 KiB
  runs for minutes, so a loose budget catches that and nothing else.

- 2026-11-23: **Hosted voice needs no new code; ElevenLabs stays out of
  version 1** (user). The question was how a reader with no GPU gets speech.
  Slice 3 already answers it: `SPEECH_CLIENT=openai` takes any server that
  serves `POST /v1/audio/speech` and `POST /v1/audio/transcriptions`, and
  `SPEECH_OPENAI_API_KEY` is there for a hosted one. ElevenLabs does not
  serve those two routes, and its own documentation is a guide away from
  them, so it is a gateway configuration (LiteLLM and similar) or a third
  speech client. Two facts to check before anyone promises the gateway
  route: the page plays Ogg/Opus only, because we send
  `response_format: "opus"`, and one base URL serves both STT and TTS, so a
  reader cannot mix two providers today. Recorded as a row for the
  OpenAI-compatible guide, not as work.

- 2026-11-23: **Slice 6's install document is written; its exit test waits for
  a GPU host.** `deploy/speech/GPU-INSTALL.md` builds the voice-models
  directory from an empty home directory -- the four frozen scripts and
  `sha256sum -c`, a second interpreter with the pinned torch, both checkpoints
  into the exact directory names the scripts hardcode, each script proven by
  hand, then over to `deploy/speech/RUNBOOK.md` §2. What it cannot do is prove
  itself: the dev machine has no CUDA card, so "install on a clean CUDA box
  from the docs alone" stays open and belongs on the GPU host.
  What the writing turned up:
  - **The "optional GPU lock" in the slice table needed no code.** The
    cross-process lock is inside the frozen scripts, which `flock` their own
    directory's `.gpu.lock` and are not ours to change; the in-process
    `GpuLock` is wanted on every host, because concurrent HTTP requests must
    fail fast with 503 rather than pile two model loads onto one card. So
    "optional" is about the *contention*, not the mechanism: on a box where
    nothing else uses the GPU the lock costs nothing and can be ignored. That
    is now section 6 of the install document rather than a setting.
  - **Three tests hold the document to the tree**
    (`tests/unit/deploy/test_gpu_install_doc.py`): the scripts it tells the
    reader to copy come from `SHA256SUMS`, the checkpoint directory names come
    from the scripts' own `MODEL` constants, and the downloads and licences
    come from `guide-gpu-speech-licenses.md`. A fourth refuses any `SPEECH_*`
    or `TTS_*` name the env examples do not define, because prose that names a
    renamed setting still reads as instructions.
  - **The GPU lock's wording was overfit to one host.** `ARCHITECTURE.md` §4,
    both speech runbooks, `design-speech-gpu-lock.md` and three source
    docstrings explained the lock by naming the author's Telegram jobs. A
    reader with a bare CUDA box has no such jobs and would read the lock as
    pointless. They now say "the host's other GPU jobs", which is what the
    lock is actually for. The three remaining mentions are about OpenClaw
    session keys, where Telegram is the point.

- 2026-11-20: **Decision 6 reversed: the four scripts ship.** Yesterday's
  answer treated them as evidence of a faithful port and nothing more.
  That was checked for licence and for identifying strings, but not for
  who imports them. `speech_worker/__main__.py` imports three of them at
  runtime, so a public tree without them cannot start the default GPU
  engine. The lesson for the next agent: before excluding a directory
  from the publish, grep for imports of it, not only for its licence.
- 2026-11-19: **Slice 6 ships in version 1** (user). The GPU speech path is
  the one the author uses daily, so publishing without it would mean the
  public repo could not run the setup it was written from. Slice 3 keeps a
  CPU and OpenAI-compatible path for users with no GPU, so slice 6 stays
  optional for them. Hermes (2b) remains an open question.
- 2026-11-19: **`reference/voice_models/` will not be published**
  (decision 6). Checking it first corrected a wrong assumption: the four
  frozen scripts carry no copyright notice and copy no upstream code --
  they import only pip packages and each other -- and the author confirmed
  they are his own work, so nothing obliged us to exclude them. They are
  excluded because they are proof for this archive, not a product. The
  tooling already agrees: `pyproject.toml` excludes `reference/` from
  `ruff` and `mypy`, while `test_no_identifying_strings.py` does scan the
  scripts and passes, so no name, tailnet or home path is in them.
  Third-party licences were read on the same day and recorded in
  `docs/onprem-jarvis/guide-gpu-speech-licenses.md`: Whisper
  large-v3-turbo MIT, Qwen3-TTS-12Hz-0.6B-CustomVoice Apache-2.0,
  `qwen-tts` 0.1.1 Apache-2.0. We redistribute none of them.
- 2026-11-04: **The rename ran** (decision 3). The distribution is
  `onprem-jarvis`, the import package `onprem_jarvis`, the systemd unit
  `onprem-jarvis-speech.service`, the compose project and image
  `onprem-jarvis` / `onprem-jarvis-bridge`, the Obsidian plug-in id
  `onprem-jarvis-voice`, and `docs/project-jarvis/` is `docs/onprem-jarvis/`.
  Two things that are not imports followed the package because they are
  derived from it: the logger tree root in `core/observability.py` (loggers
  are named from `__name__`, so the `jarvis` root would no longer match) and
  `version("jarvis")` in `agent_factory`, which reads the distribution's own
  metadata. **What deliberately did not move**, because the collision is on
  PyPI and nothing else:
  - **Wire contracts.** `X-Jarvis-Client`, `x-jarvis-correlation-id`,
    `x-jarvis-request-id` and the `application/vnd.jarvis.ogg-segments` media
    type. Renaming either side of a header breaks every deployment in the
    window where one side has updated and the other has not, and buys nothing.
  - **Configuration values.** `SPEECH_CLIENT=jarvis` names this project's own
    speech protocol, and `JARVIS_CHECKOUT`, `JARVIS_VENV`, `JARVIS_TTS_*`,
    `JARVIS_DEMO_IT` and `JARVIS_BRIDGE_CONTAINER` are read from existing
    `.env` files and shells. Same argument as the headers.
  - **The assistant's name.** `BRIDGE_NAME` defaults to `Jarvis`,
    `initialState().name` is `Jarvis`, and the UI says so. The project name
    still contains "Jarvis"; the assistant being called Jarvis is correct.
  - **Identifiers that read as the project, not the package**: `JarvisError`
    and its subclasses, `JarvisView` / `JarvisPlugin` / `JarvisSettings` in
    the plug-in, CSS class prefixes and DOM ids, the `jarvis-core` esbuild
    alias for `web/core`, and the `jarvis.page.v1` browser-storage key
    (renaming it would silently discard every reader's saved page).
- 2026-11-04: **Slice 8 complete, the denylist gate passes.** 316 identifying
  strings across 71 files, down to zero, in three passes (docs; deploy, tests
  and src; the web test fixtures). Three deploy documents were renamed to the
  roles they describe. Test fixtures kept their meaning rather than their
  words: a two-word invalid client name is still two words, a whitespace-trim
  case still has whitespace either side, a non-loopback host is still a
  routable FQDN.
  Two things the scrub turned up that were worth more than the substitutions:
  a **second hand-rolled literal denylist** hiding inside
  `tests/unit/deploy/test_env_example.py`, a tracked file publishing exactly
  the strings the gate exists to withhold, now replaced by the shared rules and
  verified strictly stronger (5 hits where the old regex caught 3); and a bug
  in the local pattern file, where a bare `\bForge\b` fired on ordinary
  English because `parse_local_rules` compiles every pattern with `IGNORECASE`
  -- seven false positives, including one in `SECURITY.md`. Fixed with an
  inline `(?-i:)` group.

- 2026-11-04: **Slices 4 and 5 merged.**
  - *Slice 4:* `hello.ack` carries an optional `capabilities` field, following
    `vault_root` as precedent, so **`PROTOCOL_VERSION` stays 10** again -- an
    optional field is invisible to an older peer and absent to a newer one.
    A backend declaring files only counts when the bridge also has file roots:
    a Files tab with no root is an empty promise. The capability decision is a
    pure function; CSS does the hiding.
  - *Slice 5:* one root `compose.yaml` with `demo` and `local` profiles. The
    bridge service carries no profile, so the existing deployments start
    unchanged. The 10-minute claim is **measured**: 41-46s to a healthy bridge,
    0.67s for a full voice turn, three real runs.
- 2026-11-04: **Playwright added**, test-only, confined to `tests/browser/`.
  It runs on arm64 (Chrome for Testing 156, 13 tests in ~13s) and has its own
  CI job so a browser-download hiccup cannot mask the Python checks. Every test
  skips with its reason when the browsers are absent, so a fresh clone is still
  green. Cost: ~19 MB of `node_modules`, ~680 MB of browser cache per version.
  **The suite was verified non-vacuous**: reintroducing a single inline style
  on one waveform bar fails 9 of its 13 tests with Chromium's own CSP refusal.
  That check is the reason to trust the other twelve.
- 2026-11-04: **There is no Tailscale-free demo**, found while building slice 5
  and now stated in the README. The bridge refuses an untrusted front end, and
  browsers will not grant a microphone over plain HTTP to a non-localhost
  origin, so a spoken reply needs `tailscale serve` whatever the profile. This
  matches the plan's stated assumption but contradicts how a quickstart would
  naturally be worded, which is why it is called out rather than left to be
  discovered.

- 2026-11-04: **Slices 7, 3 and the slice 9 scaffolding merged** to
  `feat/open-source-prep`, built in parallel worktrees.
  - *Slice 7a (speech):* refuse to start unauthenticated off-loopback; compare
    the bearer token as bytes so a non-ASCII header is a 401 and not a 500 with
    a traceback; keep script stderr out of the 502 body; refuse an oversized
    body on `Content-Length` before buffering it. A second path leak was found
    two lines from the one under repair and fixed with it.
  - *Slice 7b (bridge):* CSP, `Referrer-Policy` and `Permissions-Policy` on
    every response; the identity header is believed only behind an explicitly
    named `BRIDGE_TRUST_PROXY=tailscale`; the server refuses a non-loopback
    bind; turn text capped at 32 KiB; audio mime constrained; dotfiles not
    served. **`PROTOCOL_VERSION` deliberately NOT bumped** -- narrowing what an
    existing field accepts is not a new contract, and a bump would hard-refuse
    every deployed client over inputs none of them send. That rule is now
    written into the versioning note in `protocol/messages.py`.
  - *Slice 3:* `SPEECH_CLIENT` of `jarvis` / `openai` / `none`, shaped
    file-for-file like the slice 2 agent seam. `text_prep` moved to `core/` so
    both deployables may import it, since `bridge` may not import `speech` and
    duplicating the splitter was the only alternative.
  - *Slice 9:* MIT `LICENSE`, `CONTRIBUTING.md`, `SECURITY.md`, Actions CI, and
    the denylist gate.
- 2026-11-04: **The denylist gate uses structural patterns**
  (`*.ts.net`, home paths, emails, the repo URL) so that no personal string is
  committed to a file destined to be public. The irreducible literals -- machine
  names, the account handle, the vault -- live in a gitignored
  `tests/denylist-local.txt`, templated by a tracked `.example`. The cost is
  explicit: **public CI is a backstop, not the whole gate**, because the local
  file will not exist there, and a second test fails if that file is ever
  committed. The pre-publication scan must run on a checkout that has it.
  **Correction, 2026-12-01:** this said the test "says so in its output when
  the file is missing". It did not. The note lived only in the assertion
  message, so it appeared when the gate *failed* and never when it passed --
  which is every public run. A passing weakened gate read as proof it was
  whole. It now warns on a pass as well, and a test asserts the warning on a
  checkout without the literals.
- 2026-11-04: **`reference/voice-agent-mockup-claude.html` deleted** -- 696 KB
  referenced by nothing; `reference/` went from 740 KB to 60 KB. `SHA256SUMS`
  covers only the four `.py` scripts, so the read-only rule's real subject is
  those scripts, not the surrounding documentation.
- 2026-11-04: **Name chosen: `onprem-jarvis`** (decision 3, the last one open).
  User took the long route -- ship *usable*, not merely published -- so slices
  3 and 5 are in scope for the first release, with 2b (Hermes) and 6 (GPU
  speech) deferred: Hermes is a configuration of slice 2 if it exposes an
  OpenAI-compatible endpoint, and the GPU backend only matters to people who
  already have CUDA.
- 2026-11-04: **Execution shape.** Work runs on `feat/open-source-prep`,
  undeployed, with slices 3, 5, 7, 9 and the slice 8 denylist test built in
  parallel in isolated git worktrees and merged here. Validation is pushed
  into automated tests rather than left as manual steps, because the user is
  reviewing rather than supervising. The **rename runs last**, as one pass.
- 2026-11-04: **Security review** pinned slice 7 to eight should-fix findings
  with exact file:line locations and confirmed no secret was ever committed.
  It lives outside the repo and the vault, which is a single-copy risk.

- 2026-10-21: **Slice 2 built** (`AGENT_BACKEND=openai`). Memory is the
  bridge's: each session key's exchanges are kept by the backend and seeded
  once from the turn history, so a restart carries on and End session starts
  fresh. A leading `<think>` block is dropped. To keep files under 300 lines,
  backend settings moved to `config_agents.py` and factories to
  `agent_factory.py`. Verified live on the GPU host against a CPU-only Ollama
  (`llama3.2:1b`): a voice turn, a follow-up that remembered it, and recall
  after a bridge restart. Details: `guide-openai-compatible.md`.
- 2026-10-20: **Slice 1 built.** A backend receives the turn as parts
  (words, brief prompt, skills, files), not finished text; OpenClaw's
  prefixing moved to `agent_openclaw.openclaw_message`, byte for byte.
  `EchoAgent` declares no skills or files and the bridge drops those
  attachments. New conversation stays bridge-side: `VoiceSessions` rotates the
  key and the backend receives it. `AgentError` is the base of
  `GatewayError`; the wire code `gateway_unavailable` is unchanged.
  `AGENT_BACKEND` defaults to `openclaw`, so existing `.env` files need no
  change. The user phone-tested and approved the merge.
- 2026-10-19: **Clients:** no editor fork. A shared client core, then an
  Obsidian plug-in; a Markdown workspace is parked.
- 2026-10-19: Decisions 1-5 above (user). Hermes Agent added by the user as
  slice 2b.
- 2026-10-19: Plan created after the history scan and coupling survey.
  Cleanup (slice 0) first, as the user asked.

## Decision log, 2026-12-01

**Decision 2 widened to "publish almost everything", and the pointer gap it
hid is now a test.**

The publish runbook was written first (section 0: the stranger test edits the
tree, so it runs before the scans; the scans read the exact bytes that ship;
the publish is last because it cannot be undone). Writing it turned up a gap
nobody had chosen.

- **143 references in 114 published files pointed at 28 private documents.**
  `web/core/controller.js` told its reader to open
  `plan-audio-session-contention.md`. Those pointers are the reasons behind the
  code, which `AGENTS.md` asks every agent to leave behind, so the old rule
  kept the code and deleted its explanation. It grew one comment at a time and
  no test watched it.
- **Four rules were measured, not argued**: 143 / 72 / 25 / 1 dangling
  pointers. The user chose the last. `tests/unit/publish_set.py` now holds the
  one definition, and `test_publish_set.py` fails on the next comment that
  cites a withheld document — proven non-vacuous by adding one pointer to
  `docs/tech-debt.md`.

**Three defects in the runbook were found by running its own commands**, which
is the reason to run them:

1. The gates read `git ls-files`, so they could not run on a candidate tree
   that was not yet a repository. The build now ends with `git init` and
   `git add -A`, and section 3 commits what section 2 gated instead of
   starting again.
2. The build check compared a file count against `git ls-files | wc -l`. The
   copy adds the untracked `tests/denylist-local.txt`, so the counts matched
   while the withheld file was missing. It now tests the property — is each
   withheld path absent — and was proven in both directions.
3. The staging guard used `grep denylist-local`, which also matches
   `denylist-local.txt.example`. That file is tracked and belongs in the tree,
   so the guard reported a problem that was not there. Now `grep -Fx`.

**`test_publish_set.py` would have failed in public CI.** The public tree
withholds nothing, so the "something must be withheld" assertion fired. It
skips with a stated reason instead, because a silent pass would read as proof
the gate had run — the same fault as the weakened denylist gate corrected
earlier the same day.

**`main` was failing `scripts/check.sh`, and had been since `7b6fc9c`.**
Found while running `ruff check` by hand on the new module. Three files were
unformatted and five lint errors stood, in commits pushed earlier the same day.

The cause is not ruff and not the formatter. `core.hooksPath` was unset in this
clone, so the pre-push hook never ran. It was unset deliberately on 2026-11-19,
because a wall-clock test could not pass on this host; that budget was raised
on 2026-11-23, and the setting was never restored. `docs/tech-debt.md` carried
the instruction to restore it and nothing read it.

Fixed: the hook is enabled, `ruff format` and `ruff check --fix` were run, and
`scripts/check.sh` passes in full. Two tech-debt rows updated — one closed, one
added for the fact that nothing verifies the hook is on. **This is an argument
for publishing sooner**: GitHub Actions would have caught it on the push, and
the only reason it did not is that the repository is still private.

## Slice 9: what is left, audited 2026-12-01

Scaffolding is all present: `LICENSE`, `CONTRIBUTING.md`, `SECURITY.md`,
`README.md`, `.github/workflows/checks.yml`.

Verified on this date:

- **A fresh clone is green.** Cloned to a scratch directory without
  `tests/denylist-local.txt` and without `.env`: the Python suite exits 0
  (three browser tests and fourteen others skip with their reasons) and 736
  web core tests pass. A stranger's first `pytest` does not meet a red suite.
- **Both identifying-string gates pass over the 76 files added on 2026-11-30
  and 2026-12-01** (the durable log, the user-action events, the Obsidian host
  events, protocol v12). The only `*.ts.net` string in them is the
  `bridge.example.ts.net` placeholder the rules allow.
- **The gate now announces a partial run** (see the correction above).

Open, and each needs something this machine is not:

| What | Why it is not done here |
| --- | --- |
| `gitleaks` over the published history | Installed on the dev Pi 2026-12-06 (v8.21.2, `~/.local/bin`). Ran clean on the candidate tree; see the publish runbook §2.4 for the one historical hit and what `.gitleaks.toml` excuses |
| The fresh public repo, first commit = scrubbed tree | A publish action; the user's call and the user's account |
| "A stranger's clone reaches a spoken reply in ≤10 min" | Needs a clean VM with Docker and Tailscale. The Pi is a dev server and must not be the test host |
| Slice 2b (Hermes) | Documented and unrun, by decision. Not a blocker |

**The procedure is now written.** It is a runbook beside this plan in the
archive, and it is the one document that stays private, because it lists
the paths that must not ship. `tests/unit/publish_set.py` names it, and
that module is the single definition of what is published. It fixes the order — the stranger test
first, because it is the only step that edits the tree; then the scans, on the
exact bytes that ship; then the publish, which cannot be undone. Writing it
turned up two things the plan did not have.

- **143 references in 114 published files point at 28 private documents.**
  Source comments and READMEs cite the plans that produced them, so
  `web/core/controller.js` tells its reader to open a file the public tree does
  not contain. Nobody chose this; it accumulated one comment at a time and no
  test watches it. The runbook's section 4.1 sets out the options and
  recommends publishing `docs/plans/completed/`, which resolves 13 of the 28
  and ships the reasoning with the code. That partly reverses decision 2 and is
  the user's call.
- **Decisions 2 and 8 disagree about the three `deploy/*-SETUP.md`
  runbooks.** Decision 2 withholds "the per-machine setup runbooks"; slice 8
  then renamed those runbooks to host roles so that they would be generic, and
  they pass the gate. Section 4.2 recommends publishing them.

Also proven while writing it: `pytest ... -W error::UserWarning` turns the
weakened gate into a failure, verified in both directions — green on this
checkout, red on a clone without the literals.

Newly publishable since the last audit, and consistent with decision 2:
`docs/design/design-ios-audio-session.md`, `deploy/logging/RUNBOOK.md` and the
`web.ui.*` / `web.host.*` event tables in the two READMEs. The three plans
written on those days stay private, as plans do.


## Decision log, 2026-12-28: published

The repository is public: `github.com/<owner>/onprem-jarvis`, one
scrubbed commit of 566 files, then two fixes. The author on every commit is
the GitHub `users.noreply` address, not the personal email the history scan
found in this repository's metadata.

Every gate in the runbook's section 2 ran on the candidate bytes: the
withholding checked by property, the dangling-pointer gate, the denylist gate
with the local literals present and `-W error::UserWarning`, gitleaks over
both the tree and the one-commit history (zero), and the suite as a stranger
meets it with no `.env` and no `tests/denylist-local.txt`.

**Two defects were found by running the gates on the candidate tree rather
than on this one, and neither could have been found here.**

1. `test_plan_pointers.py` failed on the candidate tree. `publish_set.py` and
   `test_publish_set.py` must print the withheld runbook's path — saying what
   the public tree leaves out is their whole job — and in the tree where that
   file is genuinely absent, the two files defining its absence failed the
   gate. The publish would have handed a stranger a red suite on their first
   `pytest`, which the runbook's own section 2.5 forbids in as many words.
   Fixed by a narrow exemption and a test that keeps the exemption honest.
2. Two `tests/browser/attachments.test.mjs` tests had failed on **every** CI
   run since at least 2026-12-05, including the publish's own first run. They
   read a streamed reply's `textContent` as soon as its element appeared, so
   they asserted on half a sentence. `scripts/check.sh` does not run
   `tests/browser/` — it needs a ~680 MB Chromium — so CI was the only reader
   of that suite and nobody was reading CI. Fixed by `waitForReply`; both
   causes are now rows in `docs/tech-debt.md`.

### What the stranger test measured, and what it found

One agent, one macOS machine, 2026-12-10, given the working tree and nothing
else: no history, no session notes, no maintainer. It reached a spoken reply
in about three minutes, so the ten-minute budget holds — **but not from the
README alone.** Seven stuck points, recorded in full in
`docs/onprem-jarvis/findings-stranger-test-2026-12-10.md`.

Five were fixed on 2026-12-28: one image tag built twice in parallel, which
failed the first `up --build` on any machine with no cached image; a stub
inheriting the bridge's health check and so permanently `unhealthy` while
working; a reply clip that was 247 bytes of **pure digital silence** behind a
README promising you would hear a sentence; `tailscale status` printing the
login cut off at the `@`; and two README wording slips.

The sixth is not fixed and is now documented instead of left open: on Docker
Desktop, host networking is the Docker VM's loopback, so on macOS the bridge
starts, reports healthy, and is unreachable from the host and from
`tailscale serve`. Whether Docker Desktop's "Enable host networking" setting
removes it is **untested** — it is a change to the reader's whole Docker
install, so nobody is told to flip it on our say-so. The README now says in
its first screen that the quickstart is verified on Linux and does not work
as written on macOS or Windows. **The user accepted that risk on 2026-12-28
rather than wait for a retest.**

The seventh followed the sixth: the timed integration test cannot pass on
macOS for the same reason, and spent the whole 720-second build budget
failing. Its readiness clock now starts when `up` returns, so it fails in
about two minutes and says that a healthy container with no answer on the
host port points at host networking.

### What is still open, and belongs to no slice

- A Mac user cannot run the quickstart. Honest, documented, and still a real
  limit on the project's first impression.
- `microphone.test.mjs:49` is flaky on a Raspberry Pi, which is what blocks
  putting the browser suite into `scripts/check.sh`.
- The demo's reply is a chime, not the sentence the page shows. Recording it
  needs a host with the Kokoro voice this project already runs.
