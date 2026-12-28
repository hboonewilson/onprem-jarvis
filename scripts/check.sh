#!/bin/sh
# The full check suite (AGENTS.md section 7), plus the web core and the
# Obsidian plug-in. The pre-push hook (.githooks/pre-push) and the plug-in's
# release (clients/obsidian/scripts/release.ts) run it; so can you.
#
#   scripts/check.sh
#
# Uses the main checkout's .venv, so it works from any worktree; set
# JARVIS_VENV to use another.
set -eu

root=$(cd "$(dirname "$0")/.." && pwd)
common=$(cd "$root" && cd "$(git rev-parse --git-common-dir)/.." && pwd)
venv=${JARVIS_VENV:-$common/.venv}
cd "$root"
export PYTHONPATH=src

step() { printf '\n== %s\n' "$1"; }

step "ruff"
"$venv/bin/ruff" format --check . && "$venv/bin/ruff" check .
step "mypy"
"$venv/bin/mypy" --strict src/
step "pytest"
"$venv/bin/pytest" -q --cov=src --cov-fail-under=90 -p no:cacheprovider
step "web core"
node --test 'tests/unit/web/**/*.test.mjs' >/dev/null
node tests/unit/web/stub/smoke.mjs
node tests/unit/web/stub/minimal_shell.mjs
step "obsidian plug-in"
cd clients/obsidian
[ -d node_modules ] || npm ci --silent
npm run --silent check
npm test --silent >/dev/null
printf '\nAll checks passed.\n'
