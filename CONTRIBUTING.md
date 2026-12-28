# Contributing

Thanks for looking. This is a small, opinionated project: a self-hosted voice
relay between a browser (or an Obsidian plug-in) and an agent backend. The
rules below are the ones CI enforces, so they are short and real.

Read `AGENTS.md` before writing code — it is the development manual, for
humans as much as for coding agents — and `ARCHITECTURE.md` before adding a
file or an import.

## Setup

Python 3.11 or newer runs the code. **Use 3.14 to develop**, because that is
the version CI runs and the version `requirements/host.lock` is resolved for
(`scripts/lock-deps.sh`); a hash-pinned lock does not install on anything
else.

The pinned install, which is what CI does and so is the one that reproduces
its verdict:

```sh
uv venv --python 3.14 .venv
uv pip sync --python .venv/bin/python requirements/host.lock
uv pip install --python .venv/bin/python --no-deps -e .
```

Without `uv`, the unpinned equivalent. It resolves fresh versions rather than
the locked ones, so a failure here may not be yours:

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[speech,bridge,dev]'
```

**Also needed on `PATH`, and not obvious:** `git` (the documentation gates
read `git ls-files`), `rsync` (`tests/unit/test_sync_docs.py`), and **Node 22
or newer** for the `web/` tests — `node --test` takes a glob, which older Node
rejects. Adding or changing a dependency additionally needs `uv` and Docker,
because `scripts/lock-deps.sh` regenerates both locks and reads the base
image digest.

`src/onprem_jarvis/speech_worker/`'s torch side (`models.py`, `predictor.py`,
`__main__.py`) does not import in this venv and is excluded from mypy and
coverage. Its tests live in `tests/worker_torch/` and run under a separate
interpreter that has torch; see `ARCHITECTURE.md` §5.

The browser client in `web/` has no build step and no npm dependencies. Its
tests run with `node --test`, which needs Node 22 or newer. The Obsidian plug-in in `clients/obsidian/` does
have an npm toolchain of its own.

## The checks

These three must pass, in this order, before anything is done:

```sh
.venv/bin/ruff format --check . && .venv/bin/ruff check .
.venv/bin/mypy --strict src/
.venv/bin/pytest --cov=src --cov-fail-under=90
```

`scripts/check.sh` runs all three plus the `web/` and Obsidian tests. Enable
the pre-push hook once per clone:

```sh
git config core.hooksPath .githooks
```

**Do this, and check it is still set.** The hook is opt-in per clone, and
nothing verifies it. On 2026-12-01 this clone had it unset — switched off a
fortnight earlier for a timing test, and never switched back — and three
commits reached `main` with unformatted files and five lint errors. Nobody
noticed, because the repository was private and no CI ran.

CI (`.github/workflows/checks.yml`) has two jobs. `checks` runs the three
commands above. `browser` runs the `web/` unit suite and the Playwright
tests. It needs no GPU, no Docker, no Tailscale and no secrets; if a change
makes CI need any of those, the change is wrong.

**What CI does not run: the Obsidian plug-in's own tests.** They need its npm
toolchain, and only `scripts/check.sh` and the pre-push hook run them. So a
change to `web/core/` can pass CI and still break the plug-in's snapshots.
Run `scripts/check.sh` before you push, and read `clients/obsidian/TESTING.md`
if you touch either. This gap is recorded in `docs/tech-debt.md`.

## Tests come first

Test-driven, not test-eventually:

1. **Red** — write a failing pytest test that names the behavior. Run it and
   confirm it fails for the right reason.
2. **Green** — the minimum code that passes.
3. **Refactor** — clean up with the tests green.

- `pytest` only, one behavior per test, named
  `test_<unit>_<condition>_<expected_result>`.
- No network, no real filesystem or database. Use `tmp_path`, fakes or
  `unittest.mock`.
- Deterministic: seed randomness, freeze time, no `sleep`.
- Logging is a feature — assert on important events with `caplog`.
- Coverage is ≥90% per module. Only the whole-tree total is enforced
  (`--cov-fail-under=90`), so your module's own figure is on you. Never
  delete or weaken a test to make it pass.

## Size limits

- Files ≤ 300 lines. Functions ≤ 40 lines. Over either, split it.
  `tests/unit/test_file_sizes.py` enforces the file limit on `src/`; test
  files are exempt and it says why. Three modules are over and
  grandfathered, and the test fails if one of them grows.
- Full type hints on every signature; `mypy --strict` has no escape hatch.
- Google-style docstrings on every public module, class and function.
- `ruff format` decides formatting. Don't argue with it.

## Shape of a change

One concern per pull request, with a message that says *what* and *why*. Don't
reformat or refactor unrelated code while you are there. If you take a
shortcut, write it into `docs/tech-debt.md` rather than hiding it.

Nothing you commit may identify a person, a machine or a network: no real
hostnames, tailnet names, home directory paths or personal email addresses.
`tests/unit/test_no_identifying_strings.py` enforces that and explains how.

New dependencies need a conversation first, and the standard library is
preferred. **Open an issue describing what you need and why, before writing
the change** — that is the channel, and there is no other. A pull request
that adds a dependency without one will be asked to start there, however good
the change is.

If you do add one, `scripts/lock-deps.sh` regenerates both lock files, and
`tests/unit/test_dependency_locks.py` fails until you have. That script needs
`uv` and Docker.
