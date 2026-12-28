#!/usr/bin/env bash
# Bring this machine's bridge up, start to finish, with no manual commands.
#
#   bash scripts/relay-bridge-up.sh [path-to-speech-token-file]
#
# Run this ON THE BRIDGE MACHINE, from the repo checkout. It fills the two
# secrets in deploy/bridge/.env, runs the preflight, builds and starts the
# bridge, fronts it with `tailscale serve`, and prints the URL to open.
#
# The gateway token comes from this machine's own OpenClaw config. The speech
# token comes from a file: the argument if given, else Taildrop's inbox, else
# a prompt. No secret is ever printed; only character counts. Safe to re-run.
#
# See deploy/RELAY-HOST-SETUP.md.
set -uo pipefail

cd "$(dirname "$0")/.."
# The bridge loads the root .env and then deploy/bridge/.env, so the second
# wins a key set in both. Resolve the same way: the legacy file if this host
# still has one, otherwise the root file a new install creates (README.md).
# Hard-coding the legacy path made this script fail with "does not exist" on a
# correctly configured quickstart install.
if [[ -f deploy/bridge/.env ]]; then
  ENV_FILE="deploy/bridge/.env"
else
  ENV_FILE=".env"
fi
PORT="8080"

step() { echo; echo "== $* =="; }
ok()   { echo "  ok    $*"; }
warn() { echo "  warn  $*"; }
die()  { echo "  FAIL  $*" >&2; exit 1; }

# --- Put one key's value into the .env, in place, without printing it. -------
set_key() {
  local key="$1" val="$2" tmp
  [[ -n "$val" ]] || die "$key: empty value; nothing written"
  tmp="$(mktemp)" || die "cannot make a temp file"
  KEY="$key" VAL="$val" python3 -c '
import os, re, sys
key, val = os.environ["KEY"], os.environ["VAL"]
pat = re.compile(rf"^\s*(export\s+)?{re.escape(key)}=")
lines = open(sys.argv[1]).read().splitlines(keepends=True)
out, seen = [], False
for line in lines:
    out.append(f"{key}={val}\n") if pat.match(line) else out.append(line)
    seen = seen or pat.match(line) is not None
if not seen:
    out.append(f"{key}={val}\n")
open(sys.argv[2], "w").write("".join(out))
' "$ENV_FILE" "$tmp" || { rm -f "$tmp"; die "$key: rewrite failed"; }
  cat "$tmp" > "$ENV_FILE" && rm -f "$tmp"
  chmod 600 "$ENV_FILE"
  ok "$key set (${#val} chars)"
}

# --- Read a token from the terminal without echoing it. ----------------------
prompt_token() {
  printf 'Paste the speech token (not echoed), then Enter: ' >&2
  local pasted; IFS= read -rs pasted; echo >&2
  printf '%s' "$pasted" | tr -d '[:space:]'
}

# --- The speech token, from a file, Taildrop, or a prompt. -------------------
speech_token() {
  local given="${1:-}" dir found
  if [[ -n "$given" ]]; then
    [[ -f "$given" ]] || die "no such file: $given"
    head -n1 "$given" | tr -d '[:space:]'
    return
  fi
  dir="$(mktemp -d)"
  local err; err="$(tailscale file get "$dir" 2>&1)"
  # Taildrop needs root unless --operator is set, and that error is not
  # "the inbox is empty": say which it was instead of silently prompting.
  if [[ "$err" == *"Access denied"* || "$err" == *"access denied"* ]]; then
    if sudo -n true 2>/dev/null; then
      err="$(sudo -n tailscale file get "$dir" 2>&1)"
    else
      rmdir "$dir" 2>/dev/null
      if [[ "${PASTE:-}" == "1" ]]; then
        prompt_token
        return
      fi
      die "Taildrop needs permission this user does not have.
        Grant it once, then re-run this script:
          sudo tailscale set --operator=\$USER
        To type the token in by hand instead:
          PASTE=1 bash scripts/relay-bridge-up.sh"
    fi
  fi
  found="$(find "$dir" -type f -print -quit 2>/dev/null)"
  if [[ -n "$found" ]]; then
    head -n1 "$found" | tr -d '[:space:]'
    find "$dir" -type f -exec shred -u {} + 2>/dev/null
    rmdir "$dir" 2>/dev/null
    return
  fi
  rmdir "$dir" 2>/dev/null
  if [[ "${PASTE:-}" == "1" ]]; then
    prompt_token
    return
  fi
  die "Taildrop's inbox is empty, so there is no speech token to read.
        Ask the GPU host to send it again, then re-run this script.
        To type it in by hand instead:  PASTE=1 bash scripts/relay-bridge-up.sh"
}

step "0. The checkout"
ok "$(git rev-parse --short HEAD) on $(git rev-parse --abbrev-ref HEAD)"
[[ -f "$ENV_FILE" ]] || die "$ENV_FILE is missing; copy .env.example (at the repository root) to it"

step "1. This machine's gateway token"
# gateway.auth.mode is a shared token, so the gateway's own token is the
# bridge's. `openclaw config get` MASKS secrets, so read the file instead and
# refuse anything that looks like the mask: writing it produces a startup loop
# with "gateway token mismatch", which is slow to recognise.
cfg="$(timeout 30 openclaw config file 2>/dev/null | tail -1)"
[[ -f "$cfg" ]] || die "cannot find this machine's OpenClaw config (openclaw config file)"
gw="$(CFG="$cfg" python3 -c '
import json, os, sys
node = json.load(open(os.environ["CFG"]))
for part in ("gateway", "auth", "token"):
    if not isinstance(node, dict) or part not in node:
        sys.exit("missing gateway.auth.token")
    node = node[part]
if not isinstance(node, str):
    sys.exit("gateway.auth.token is not a literal string (a provider ref?)")
print(node.strip())
' 2>&1)" || die "$gw"
case "${gw,,}" in
  ""|*redact*|*hidden*|*'*'*) die "gateway.auth.token reads as a mask, not a token. Read it from $cfg yourself and set OPENCLAW_GATEWAY_TOKEN in $ENV_FILE." ;;
esac
[[ ${#gw} -ge 16 ]] || die "gateway.auth.token is only ${#gw} chars; that is not a real token"
set_key OPENCLAW_GATEWAY_TOKEN "$gw"
unset gw

step "2. the GPU host's speech token"
tok="$(speech_token "${1:-}")"
[[ ${#tok} -ge 24 ]] || die "that token is ${#tok} chars; the speech service requires at least 24. Re-send it from the GPU host."
set_key SPEECH_API_TOKEN "$tok"
unset tok

step "3. Preflight"
bash scripts/bridge-preflight.sh || die "preflight failed; fix its FAIL lines and re-run this script"

step "4. Build and start the bridge"
docker compose -f deploy/bridge/compose.yaml up -d --build || die "compose up failed"

step "5. Wait for it to answer"
for _ in $(seq 1 30); do
  code="$(curl -s -m 3 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/healthz" || true)"
  [[ "$code" == "200" ]] && break
  sleep 2
done
[[ "${code:-}" == "200" ]] \
  || die "no /healthz on 127.0.0.1:$PORT after 60s. Logs: docker compose -f deploy/bridge/compose.yaml logs --tail 50"
ok "the bridge answers /healthz"

step "6. Front it with Tailscale"
# serve, like Taildrop, needs root unless --operator is set, and it reports
# that by printing an error while still exiting 0 — so check the status, not $?.
ts() { if sudo -n true 2>/dev/null; then sudo -n tailscale "$@"; else tailscale "$@"; fi; }
served() { ts serve status 2>/dev/null | grep -v '^No serve config' | grep -q "127.0.0.1:$PORT"; }
if served; then
  ok "already serving $PORT"
else
  ts serve --bg "$PORT" >/dev/null 2>&1
  served || die "could not start tailscale serve. Run it yourself:
          sudo tailscale serve --bg $PORT
        Or grant this user permission once:
          sudo tailscale set --operator=\$USER"
  ok "serving $PORT over HTTPS"
fi

step "Done"
echo "  Open this on your phone, signed in to the tailnet:"
echo "    https://$(tailscale status --json 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')/"
echo
echo "  Logs:  docker compose -f deploy/bridge/compose.yaml logs -f"
echo "  Stop:  docker compose -f deploy/bridge/compose.yaml down"
