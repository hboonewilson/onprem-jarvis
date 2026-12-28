#!/usr/bin/env bash
# Expose this GPU host's speech service to another machine's bridge, over the tailnet.
#
#   scripts/speech-expose.sh [--port 8443] [--check]
#
# Before running it: put the same token in this host's own deploy/bridge/.env
# and rebuild that bridge, or its voice turns fail with 401 once the
# service starts requiring the token.
#
# Run this ON THE GPU HOST, from the repo checkout, after `SPEECH_API_TOKEN` is in
# the repo's .env. It restarts the speech service, fronts it with
# `tailscale serve` on a port of its own, and proves the token works. It never
# prints the token, and it never creates one: you generate it
# (`openssl rand -base64 32`) and paste it into the two .env files yourself.
#
# --check does the verification only: no restart, no serve.
#
# See deploy/speech/RUNBOOK.md section 6, including the tailnet ACL, which this
# script cannot set for you (optional while the tailnet is only yours).
set -euo pipefail

PORT=8443
CHECK_ONLY=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --port) PORT="$2"; shift 2 ;;
    --check) CHECK_ONLY=1; shift ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done

cd "$(dirname "$0")/.."
ENV_FILE=".env"
SPEECH_URL="http://127.0.0.1:8090"

die() { echo "FAIL: $*" >&2; exit 1; }
ok() { echo "  ok   $*"; }

# The token is read, never echoed. `set -a` would export every other value in
# the file too, so this picks out the one line.
read_token() {
  [[ -f "$ENV_FILE" ]] || die "$ENV_FILE not found. Run this from the repo checkout on the GPU host."
  local raw
  raw="$(grep -E '^[[:space:]]*(export[[:space:]]+)?SPEECH_API_TOKEN=' "$ENV_FILE" \
    | tail -1 | sed -E 's/^[^=]*=//; s/^"(.*)"$/\1/; s/^'"'"'(.*)'"'"'$/\1/')" || true
  printf '%s' "$raw"
}

echo "1. The token in $ENV_FILE"
TOKEN="$(read_token)"
[[ -n "$TOKEN" ]] || die "SPEECH_API_TOKEN is not set in $ENV_FILE.
     Generate one with: openssl rand -base64 32
     Add the line SPEECH_API_TOKEN=<that value> to $ENV_FILE, and put the same
     value in the calling bridge's deploy/bridge/.env. Then run this again."
(( ${#TOKEN} >= 24 )) || die "SPEECH_API_TOKEN is ${#TOKEN} characters; the service needs 24 or more."
ok "set, ${#TOKEN} characters (value not shown)"

if (( CHECK_ONLY == 0 )); then
  echo "2. Restarting onprem-jarvis-speech so it picks the token up"
  systemctl --user restart onprem-jarvis-speech
  for _ in $(seq 1 60); do
    [[ "$(curl -s -o /dev/null -w '%{http_code}' "$SPEECH_URL/health" || true)" == 200 ]] && break
    sleep 1
  done
  ok "service is up"
else
  echo "2. Restart skipped (--check)"
fi

echo "3. The service says it is authenticated"
if journalctl --user -u onprem-jarvis-speech -n 50 --output=cat 2>/dev/null \
    | grep -q '"event": *"speech.auth.disabled"'; then
  die "the service logged speech.auth.disabled: it did not see SPEECH_API_TOKEN.
     The unit reads the repo's .env; check the variable is in the file this
     script just read, then restart and run with --check."
fi
ok "no speech.auth.disabled in the recent log"

echo "4. Loopback behaviour"
[[ "$(curl -s -o /dev/null -w '%{http_code}' "$SPEECH_URL/health")" == 200 ]] \
  || die "/health did not answer 200. Is onprem-jarvis-speech running?"
ok "/health 200 without a token, as designed"
code="$(curl -s -o /dev/null -w '%{http_code}' "$SPEECH_URL/ready")"
[[ "$code" == 401 ]] || die "/ready answered $code without a token, expected 401.
     401 is what proves the gate is on. 200 means the token never reached the process."
ok "/ready 401 without a token"
code="$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $TOKEN" "$SPEECH_URL/ready")"
[[ "$code" == 200 ]] || die "/ready answered $code with the token, expected 200.
     503 means the worker is still loading (~6 s) or an asset is missing: see
     curl -s -H 'Authorization: Bearer ...' $SPEECH_URL/ready"
ok "/ready 200 with the token"

if (( CHECK_ONLY == 0 )); then
  echo "5. tailscale serve on :$PORT  (serve, never funnel)"
  tailscale serve --bg "--https=$PORT" "$SPEECH_URL"
else
  echo "5. tailscale serve (current state)"
fi
tailscale serve status || true

HOSTNAME_TS="$(tailscale status --json 2>/dev/null | python3 -c \
  'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))' 2>/dev/null || true)"
echo
echo "Done. Speech is at https://${HOSTNAME_TS:-<this machine>.<tailnet>.ts.net}:$PORT"
echo "On the other machine, put these in deploy/bridge/.env:"
echo "  STT_URL=https://${HOSTNAME_TS:-<gpu-host>.<tailnet>.ts.net}:$PORT/v1/audio/transcriptions"
echo "  TTS_URL=https://${HOSTNAME_TS:-<gpu-host>.<tailnet>.ts.net}:$PORT/v1/audio/speech"
echo "  SPEECH_API_TOKEN=<the same value as here>"
echo
echo "This host's own bridge needs the same SPEECH_API_TOKEN in its deploy/bridge/.env"
echo "(and a rebuild), or its turns get 401 (deploy/speech/RUNBOOK.md section 6)."
echo
echo "Optional, once someone else is on the tailnet: an ACL limiting ${PORT} to"
echo "your own machines (deploy/speech/RUNBOOK.md section 6, step 3)."
