#!/usr/bin/env bash
# Mirror this repository's `docs/` into an Obsidian vault folder, so the plans
# can be read on a phone.
#
#   ./scripts/sync-docs.sh            copy docs -> vault, removing stale copies
#   ./scripts/sync-docs.sh --check    report what would change; exit 1 if any
#
# The destination comes from JARVIS_VAULT_DOCS and from nowhere else. Point it
# at a folder *inside* a vault that holds nothing but this mirror:
#
#   JARVIS_VAULT_DOCS=~/my-vault/work/onprem-jarvis ./scripts/sync-docs.sh
#
# The copy is one way, by design. The repository is the single source of truth,
# and the script this replaces (deleted 2026-11-04, `9afa46f`) proved why: it
# synced both ways from a hand-written file list, so the list fell behind the
# tree and either side could win. Edits go in the repository; this only
# publishes them. Markdown is all it touches, so anything else of yours in the
# destination is left where it is.

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
#: Overridden only by the tests, which mirror a miniature tree in a tmp_path.
DOCS_DIR="${JARVIS_DOCS_DIR:-${REPO_DIR}/docs}"
VAULT_DOCS="${JARVIS_VAULT_DOCS:-}"

log() { printf '[sync-docs] %s\n' "$*"; }
fail() { printf '[sync-docs] ERROR: %s\n' "$*" >&2; exit 1; }

[[ -n "$VAULT_DOCS" ]] || fail "Set JARVIS_VAULT_DOCS to the vault folder that holds the mirror,
e.g. JARVIS_VAULT_DOCS=~/my-vault/work/onprem-jarvis $0"
[[ -d "$VAULT_DOCS" ]] || fail "JARVIS_VAULT_DOCS is not a directory: ${VAULT_DOCS}
Create it first; this script will not make a folder inside your vault for you."
[[ -d "$DOCS_DIR" ]] || fail "No docs directory to mirror: ${DOCS_DIR}"
# A vault root holds everything the person owns. Mirroring into it would mix
# our files with theirs, and --delete would then have the run of the vault.
[[ ! -d "${VAULT_DOCS}/.obsidian" ]] || fail "${VAULT_DOCS} is a vault root (it has .obsidian).
Point JARVIS_VAULT_DOCS at a folder inside the vault instead."

# Markdown only, every subdirectory, and nothing else in the destination is
# deleted: rsync protects excluded files from --delete unless asked otherwise.
filters=(--include='*/' --include='*.md' --exclude='*')

if [[ "${1:-}" == "--check" ]]; then
  changes="$(rsync -rtin --delete "${filters[@]}" "${DOCS_DIR}/" "${VAULT_DOCS}/")"
  if [[ -n "$changes" ]]; then
    printf '%s\n' "$changes"
    log "The mirror is behind. Run $0 to update it."
    exit 1
  fi
  log "The mirror matches ${DOCS_DIR}."
  exit 0
fi

if [[ $# -gt 0 ]]; then
  printf 'Usage: %s [--check]\n' "$0" >&2
  exit 2
fi

rsync -rti --delete "${filters[@]}" "${DOCS_DIR}/" "${VAULT_DOCS}/"
log "Mirrored ${DOCS_DIR} -> ${VAULT_DOCS}"
