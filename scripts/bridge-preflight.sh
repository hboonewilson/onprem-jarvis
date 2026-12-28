#!/usr/bin/env bash
# Check everything a bridge needs before (and after) `docker compose up`.
#
#   scripts/bridge-preflight.sh
#
# Run this ON THE MACHINE THE BRIDGE WILL RUN ON, from the repo checkout, once
# deploy/bridge/.env is filled in. It checks the .env, this machine's OpenClaw
# gateway, the speech service it is pointed at (loopback or the GPU host's over the
# tailnet), the Files tab's folders, and Tailscale. Then it reports on the
# bridge itself, which is fine to be down the first time.
#
# Nothing here changes anything. Secrets are read from the .env and never
# printed. See deploy/RELAY-HOST-SETUP.md.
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
FAILED=0

ok()   { echo "  ok    $*"; }
warn() { echo "  warn  $*"; }
bad()  { echo "  FAIL  $*"; FAILED=1; }

value() {
  # One value out of the .env, unquoted. Never echoed by the caller unless safe.
  [[ -f "$ENV_FILE" ]] || return 0
  grep -E "^[[:space:]]*(export[[:space:]]+)?$1=" "$ENV_FILE" | tail -1 \
    | sed -E 's/^[^=]*=//; s/^"(.*)"$/\1/; s/^'"'"'(.*)'"'"'$/\1/'
}

required() {
  local key="$1" val
  val="$(value "$key")"
  if [[ -z "$val" ]]; then
    bad "$key is not set in $ENV_FILE"
  elif [[ "${val,,}" == changeme || "${val,,}" == change_me \
       || "${val,,}" == replace_me* || "${val,,}" == "<"*">" \
       || "${val,,}" == todo || "${val,,}" == xxx ]]; then
    bad "$key is still a placeholder ($val)"
  else
    ok "$key is set"
  fi
}

listening() { (exec 3<>"/dev/tcp/$1/$2") 2>/dev/null; }

echo "== 0. The checkout =="
git rev-parse --short HEAD >/dev/null 2>&1 \
  && ok "repo at $(git rev-parse --short HEAD) on $(git rev-parse --abbrev-ref HEAD)" \
  || warn "not a git checkout"
[[ -d web ]] && ok "web/ present" || bad "web/ is missing; the bridge serves it"

echo "== 1. $ENV_FILE =="
if [[ ! -f "$ENV_FILE" ]]; then
  bad "$ENV_FILE does not exist.
        cp .env.example $ENV_FILE  and fill it in.
        (deploy/bridge/RUNBOOK.md section 0 explains which of the two to use.)"
else
  ok "exists"
  for key in BRIDGE_PORT BRIDGE_ALLOWED_USERS; do
    required "$key"
  done
  # Only the configured backends. Demanding the OpenClaw and jarvis-mode
  # values of every host made PREFLIGHT OK unreachable for the openai agent
  # and speech backends, which README.md offers as first-class seams.
  if [[ "$(value AGENT_BACKEND)" == "openclaw" ]]; then
    for key in OPENCLAW_GATEWAY_URL OPENCLAW_GATEWAY_TOKEN OPENCLAW_SESSION_KEY; do
      required "$key"
    done
  else
    ok "AGENT_BACKEND=$(value AGENT_BACKEND); OPENCLAW_* not required"
  fi
  if [[ "$(value SPEECH_CLIENT)" == "jarvis" ]]; then
    for key in STT_URL TTS_URL; do
      required "$key"
    done
  else
    ok "SPEECH_CLIENT=$(value SPEECH_CLIENT); STT_URL/TTS_URL not required"
  fi
fi

PORT="$(value BRIDGE_PORT)"; PORT="${PORT:-8080}"
GATEWAY="$(value OPENCLAW_GATEWAY_URL)"
STT="$(value STT_URL)"
TOKEN="$(value SPEECH_API_TOKEN)"
CLIENT="$(value SPEECH_CLIENT_NAME)"

echo "== 2. This machine's OpenClaw gateway =="
if [[ -z "$GATEWAY" ]]; then
  warn "skipped: OPENCLAW_GATEWAY_URL is not set"
else
  host="$(printf '%s' "$GATEWAY" | sed -E 's#^[a-z]+://##; s#/.*##; s#:.*##')"
  gport="$(printf '%s' "$GATEWAY" | sed -E 's#^[a-z]+://[^:/]+:?##; s#/.*##')"
  gport="${gport:-18789}"
  if listening "$host" "$gport"; then
    ok "something is listening on $host:$gport"
  else
    bad "nothing is listening on $host:$gport.
        The bridge drives THIS machine's agent, so the gateway must be here.
        Start OpenClaw, or fix OPENCLAW_GATEWAY_URL."
  fi
fi

echo "== 3. Speech =="
if [[ -z "$STT" ]]; then
  warn "skipped: STT_URL is not set"
else
  BASE="${STT%/v1/audio/transcriptions}"
  [[ "$BASE" == "$STT" ]] && warn "STT_URL does not end in /v1/audio/transcriptions"
  LOOPBACK=0
  [[ "$BASE" == *127.0.0.1* || "$BASE" == *localhost* ]] && LOOPBACK=1
  if (( LOOPBACK == 1 )); then
    ok "pointed at this machine's loopback"
    [[ -n "$TOKEN" ]] && warn "SPEECH_API_TOKEN is set for a loopback service; harmless if it matches"
  else
    ok "pointed at another machine: ${BASE}"
    [[ -n "$TOKEN" ]] || bad "SPEECH_API_TOKEN is not set, and speech is not on loopback.
        A remote speech service refuses every route but /health without it.
        Copy the value from that machine's speech .env."
  fi
  code="$(curl -s -m 10 -o /dev/null -w '%{http_code}' "$BASE/health" || true)"
  if [[ "$code" == 200 ]]; then
    ok "/health 200 — reachable"
  else
    bad "/health answered '${code:-nothing}'.
        000 means unreachable: check Tailscale, the URL, and that
        \`tailscale serve status\` on the speech machine lists that port.
        404 means the URL's host or port is right but the path is not."
  fi
  if [[ -n "$TOKEN" ]]; then
    code="$(curl -s -m 20 -o /dev/null -w '%{http_code}' \
      -H "Authorization: Bearer $TOKEN" "$BASE/ready" || true)"
    case "$code" in
      200) ok "/ready 200 with our token — the token is accepted" ;;
      401) bad "/ready 401: this SPEECH_API_TOKEN is not the one that machine expects." ;;
      503) warn "/ready 503: accepted, but the worker is still loading or an asset is missing" ;;
      *)   bad "/ready answered '${code:-nothing}'" ;;
    esac
  fi
fi

echo "== 4. The Files tab's folders =="
any_root=0
for slot in FILES_ROOT_1 FILES_ROOT_2; do
  root="$(value "$slot")"
  [[ -z "$root" ]] && continue
  any_root=1
  if [[ "$root" != /* ]]; then
    bad "$slot is not an absolute path: $root"
  elif [[ -d "$root" ]]; then
    ok "$slot -> $root"
  else
    bad "$slot -> $root does not exist on this machine.
        Compose would create an empty directory and the Files tab would show nothing."
  fi
done
(( any_root == 1 )) || ok "no folder slots set; the Files tab will be off"

echo "== 5. Tailscale =="
if ! command -v tailscale >/dev/null; then
  bad "tailscale is not installed; the page is only reachable through it"
else
  if tailscale status >/dev/null 2>&1; then
    ok "up as $(tailscale status --json | python3 -c \
      'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))' 2>/dev/null \
      || echo "this machine")"
  else
    bad "tailscale is installed but not up: run \`sudo tailscale up\`"
  fi
  serve_status="$(tailscale serve status 2>/dev/null | grep -v '^No serve config' || true)"
  if [[ -n "$serve_status" ]]; then
    ok "serve is configured:"
    printf '%s\n' "$serve_status" | sed 's/^/        /'
  else
    warn "nothing is served yet. After the bridge is up: tailscale serve --bg $PORT"
  fi
fi

echo "== 6. The bridge itself =="
if command -v docker >/dev/null; then
  ok "docker present ($(docker --version | cut -d, -f1))"
  docker compose version >/dev/null 2>&1 \
    && ok "docker compose present" \
    || warn "no \`docker compose\`; use the host fallback in deploy/bridge/RUNBOOK.md"
else
  warn "no docker; use the host fallback in deploy/bridge/RUNBOOK.md"
fi
code="$(curl -s -m 5 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/healthz" || true)"
if [[ "$code" == 200 ]]; then
  ok "the bridge answers /healthz on 127.0.0.1:$PORT"
else
  warn "no bridge on 127.0.0.1:$PORT yet (got '${code:-nothing}'). Expected before first start."
fi

echo
echo "This machine will call speech as client '${CLIENT:-bridge}'."
if (( FAILED == 0 )); then
  echo "PREFLIGHT OK. Next: docker compose -f deploy/bridge/compose.yaml up -d --build"
else
  echo "PREFLIGHT FAILED. Fix the FAIL lines above and run this again."
fi
exit "$FAILED"
