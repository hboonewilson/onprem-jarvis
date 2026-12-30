# AGENTS.md

You are a coding agent working in this repository. Humans steer, agents execute.
This file is a **map, not a manual**. Read it fully, then follow the pointers.
If something you need is not written down in this repo, it does not exist. Ask, or propose adding it to `docs/`.

---

## 1. Where things live

`ARCHITECTURE.md` owns the layout, the import rules and the GPU rules. Read it
before you add a file or an import. In `reference/voice_models/`, the four
scripts listed in `SHA256SUMS` are **byte-frozen** — they must stay identical
to what runs on the GPU host, and a runbook step verifies that with
`sha256sum -c`. The README and the requirements file beside them are ours and
are maintained normally. `ARCHITECTURE.md` §2 gives the full rule.

| Need | Go to |
| --- | --- |
| Layout, imports, GPU rules, the `web/` exemption | `ARCHITECTURE.md` |
| Setting it up, from a clone to a spoken reply | `docs/QUICKSTART.md` |
| What to build and why | `docs/onprem-jarvis/spec-v0-1.md` |
| What the host roles mean | `docs/design/design-host-role-names.md` |
| Bringing it up on the GPU host | `deploy/GPU-HOST-SETUP.md` |
| Building the GPU speech install from nothing | `deploy/speech/GPU-INSTALL.md` |
| A second bridge on a relay host, against the GPU host's speech | `deploy/RELAY-HOST-SETUP.md`, `docs/design/design-two-host-relay.md` |
| Turning traces on, and what they cannot tell you | `deploy/tracing/RUNBOOK.md` |
| Keeping the bridge's log through a rebuild, and for 90 days | `deploy/logging/RUNBOOK.md` |
| Why playback must stay out of the microphone's way on iOS | `docs/design/design-ios-audio-session.md` |
| Why only `tailscale serve` may front the bridge | `docs/design/design-bridge-trust-model.md` |
| Testing from a laptop browser | `deploy/LAPTOP-SETUP.md` |
| The browser client and its core | `web/README.md`, `web/core/README.md` |
| The Obsidian plug-in | `clients/obsidian/README.md`, `clients/obsidian/TESTING.md` |
| Design decisions and rationale | `docs/design/` (one file per decision) |
| In-flight work | `docs/plans/active/` → `docs/plans/completed/` |
| Known shortcuts | `docs/tech-debt.md` — add to it, never hide debt |
| Reading these docs in Obsidian | `scripts/sync-docs.sh` mirrors `docs/` one way into `$JARVIS_VAULT_DOCS`; `--check` reports drift |
| What the docs may claim, and what is tested | `tests/unit/doc_claims.py` |
| Which gates exist, and the command that runs them all | `doc_claims.DOC_GATES`, `tests/unit/test_doc_gates.py`, section 7 |

`web/` is browser JavaScript with no build step, so it is exempt from sections
4 and 7; `ARCHITECTURE.md` §5 gives the rules that replace them. Everything
under `src/` and `tests/` follows this file.

Before starting non-trivial work: write or update a plan in `docs/plans/active/`.
When you learn something a future agent would need (a gotcha, a convention, a decision), write it into `docs/`.

**A document is an instruction or a record, and the difference is enforced.**
An instruction must be true *now*, because a reader follows it: `README.md`,
`ARCHITECTURE.md`, this file, the `deploy/` runbooks, `docs/design/`. A record
was true on its date and says so: everything in `docs/plans/`, and the dated
findings, reviews and user tests in `docs/onprem-jarvis/`. A record may name a
file that has since been deleted — that is what a record is for. An
instruction may not. `tests/unit/doc_claims.py` holds the list, and the gates
in `doc_claims.DOC_GATES` hold the tree to it: every path, setting, event name
and protocol version an instruction prints must exist, and every record must
name its date. Section 7 has the command that runs all of them. **If you
change code, run them** — they fail on the document, not on your change, and
they are the only thing that notices.

Two of them are not about documents at all, and are the ones most often
forgotten: `tests/unit/test_doc_events.py` holds the event tables in both
directions, and `tests/unit/deploy/test_env_example.py` holds `.env.example`
to the code that reads the environment. Adding a logged event or a setting
means editing a document, whatever the code change looked like.
**Diagrams are Mermaid**, not ASCII: topology, flow, and state machines in
`flowchart`, `stateDiagram-v2`, or `sequenceDiagram`. Wire formats, file trees,
and route lists stay as text.

## 2. Workflow: TDD, always

1. **Red**: write a failing pytest unit test describing the behavior. Run it and confirm it fails for the right reason.
2. **Green**: write the minimum code to pass.
3. **Refactor**: clean up with tests green. Apply DRY/KISS/SOLID here, not before.
4. Run the full check suite (section 7) before declaring done.

Testing rules:
- `pytest` only. Unit tests per module; no network, no real filesystem/DB (use `tmp_path`, fakes, or `unittest.mock`).
- Name tests by behavior: `test_<unit>_<condition>_<expected_result>`.
- One behavior per test. Arrange / Act / Assert.
- Shared fixtures go in the nearest `conftest.py`, never copy-pasted.
- Tests must be deterministic: seed randomness, freeze time, no sleeps.
- Use `caplog` to assert that important events are logged (logging is a feature, test it).
- Coverage target: ≥90% per module. **What is enforced is the whole-tree
  total** (`fail_under = 90` in `pyproject.toml`), so a module can fall to
  zero while the suite stays green. The per-module figure is the standard a
  reviewer holds you to, not a gate. Never delete or weaken a test to make
  it pass.

---

## 3. Design principles

- **Modular OOP.** Each module has one clear responsibility and a small public API (exported via `__init__.py`). Everything else is private (`_name`).
- **SOLID.** Above all D: **inject dependencies through `__init__`**; never construct collaborators internally. This is what makes code testable. Small interfaces are `typing.Protocol` or `abc.ABC`.
- **DRY.** Search for an existing helper before writing one. Shared logic goes in a shared module, not duplicated.
- **KISS.** Simplest thing that passes the tests. No speculative abstractions, no unused parameters, no cleverness.
- **Boring tech.** Prefer the standard library and well-known, stable libraries. Ask before adding a dependency.
- **Validate at the boundary.** Parse external input (files, env, APIs, user input) into typed objects (`dataclass` / `pydantic`) at the edge. Never pass raw dicts deep into the code or guess at data shapes.
- **Fail loudly.** Raise specific custom exceptions (defined per module in `exceptions.py`). Never swallow exceptions; never bare `except:`.

---

## 4. Code style

- Python 3.11+, full type hints on every function signature. Must pass `mypy --strict`.
- Formatting/linting: `ruff format` + `ruff check`. Don't argue with the formatter.
- Files ≤ 300 lines, functions ≤ 40 lines. If longer, split it.
  `tests/unit/test_file_sizes.py` holds `src/` to the file limit and names
  the three modules that were already over on 2026-12-03. Test files are
  exempt, with the reason stated there.
- Names say what things are: `InvoiceParser.parse_line()`, not `Helper.do()`.
- Constants in `UPPER_SNAKE`, no magic numbers inline.

**Comments / docstrings** (Google style) on every public module, class, method and function:

```python
class RateLimiter:
    """Limits calls per time window for a single key.

    Args:
        max_calls: Calls allowed per window.
        window_s: Window length in seconds.
    """

    def acquire(self, key: str) -> bool:
        """Try to take a slot for `key`.

        Returns:
            True if the call is allowed, False if rate-limited.

        Raises:
            ValueError: If `key` is empty.
        """
```

Inline comments explain **why**, never **what**. Delete commented-out code.

---

## 5. Logging & observability (non-negotiable)

Code must be **legible to the next agent debugging it**. If a failure can't be diagnosed from logs and traces alone, the code isn't done.

**Stack:** stdlib `logging` emitting **structured JSON**, plus **OpenTelemetry** for traces and metrics, exported via **OTLP**. Everything is configured once in `core/observability.py`. Modules never call `logging.basicConfig` or create exporters.

Rules:
- Get loggers with `logger = get_logger(__name__)` from `core.observability`. Never `print()`.
- Log **events with fields**, not prose: `logger.info("bridge.agent.echo.replied", extra={"chars": n})`.
  Event names are lowercase and dot-separated, and the **first segment is the
  service, not the Python module**: `bridge.`, `speech.`, `web.`, `client.`.
  So the echo backend's ready event is `bridge.agent.echo.ready`, not
  `agent_echo.ready`. An earlier version of this line said
  `<module>.<noun>.<verb>`, which no shipped name follows; every one of the
  70-odd names in `src/` carries a service prefix. Nothing fails if you get
  this wrong, so get it right here.
- Every log line automatically carries `trace_id` and `span_id` (injected by the observability module) so logs join to traces.
- Levels: `DEBUG` internals · `INFO` business events · `WARNING` recoverable/degraded · `ERROR` failed operation (use `logger.exception` inside `except` to keep the stack trace).
- **Never log secrets or PII** (tokens, passwords, full emails, raw payloads). Log IDs and sizes instead.
- Wrap every public method that does I/O or meaningful work with the `@traced` decorator. It must:
  - open an OTel span named `<module>.<Class>.<method>`
  - record duration (ms) as a histogram metric and on the span
  - record success/failure status and exception type
- Use counters for things worth counting (`records.processed`, `cache.miss`) and histograms for sizes/durations.
- Error messages should say **what happened, with what input, and what to try next**. A future agent reads them as instructions.
- Tests run with an in-memory span exporter so spans and metrics can be asserted, never with a real collector.

---

## 6. Making changes

- Small, focused changes. One concern per commit/PR; describe *what* and *why*.
- Match existing patterns, unless they are bad. If a pattern is bad, don't copy it: note it in `docs/tech-debt.md` or fix it in a separate change.
- Don't modify unrelated code "while you're there."
- If you're blocked or a requirement is ambiguous, stop and state what is missing (a tool, a doc, a decision) rather than guessing.

---

## 7. Definition of done

All must pass, in this order:

```bash
ruff format --check . && ruff check .
mypy --strict src/
pytest --cov=src --cov-fail-under=90
```

`scripts/check.sh` runs these plus the web and Obsidian plug-in tests. A
pre-push hook runs it on every push; enable it once per clone with
`git config core.hooksPath .githooks`.

**Check that setting rather than assuming it.** The hook is opt-in and nothing
verifies it. It was unset in this clone on 2026-12-01 — switched off a
fortnight earlier for a timing test and never switched back — and three
commits reached `main` failing `ruff`. CI does not cover the plug-in's own
tests either (`docs/tech-debt.md`), so `scripts/check.sh` is the only gate
that runs everything.

The Obsidian plug-in (`clients/obsidian/`) has its own layers: snapshot tests,
e2e in real Obsidian, and a phone check read from the bridge log. Read
`clients/obsidian/TESTING.md` before changing it or `web/core/`.

Plus:
- [ ] Tests written first and describe the behavior
- [ ] Public API has docstrings
- [ ] New code paths emit structured logs and `@traced` spans
- [ ] No secrets/PII in logs
- [ ] `docs/` updated if behavior, architecture, or conventions changed
- [ ] The documentation gates pass. All of them, which is more than you
      probably think -- `tests/unit/test_doc_events.py` and
      `tests/unit/test_doc_protocol_fields.py` are the two a new logged event
      or a new protocol field trips, and an earlier version of this checklist
      left both out:

      ```sh
      .venv/bin/pytest tests/unit/test_doc_gates.py \
        tests/unit/test_doc_paths.py tests/unit/test_doc_names.py \
        tests/unit/test_doc_versions.py tests/unit/test_doc_records.py \
        tests/unit/test_doc_events.py tests/unit/test_doc_index.py \
        tests/unit/test_doc_links.py tests/unit/test_doc_protocol_fields.py \
        tests/unit/test_plan_pointers.py tests/unit/test_script_paths.py \
        tests/unit/test_architecture_doc.py tests/unit/test_file_sizes.py \
        tests/unit/deploy/test_env_example.py \
        tests/unit/deploy/test_substitution_docs.py
      ```

      `doc_claims.DOC_GATES` is the list, and `tests/unit/test_doc_gates.py`
      fails when this block and that list disagree. Add a gate to both.
- [ ] Plan moved to `docs/plans/completed/` with a short decision log
