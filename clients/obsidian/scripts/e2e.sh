#!/bin/sh
# Run the e2e tests (wdio.conf.mts) in real Obsidian.
#
#   npm run e2e
#
# Without a display (a headless host) it starts a virtual one. Xvfb need
# not be installed: if it is missing, this unpacks Ubuntu's xvfb package into
# .e2e-cache/ with apt-get download, which needs no sudo.
set -eu

here=$(cd "$(dirname "$0")/.." && pwd)
cd "$here"
npm run --silent build

if [ -z "${DISPLAY:-}" ]; then
  xvfb=$(command -v Xvfb || true)
  if [ -z "$xvfb" ]; then
    dir="$here/.e2e-cache/xvfb"
    if [ ! -x "$dir/usr/bin/Xvfb" ]; then
      mkdir -p "$dir"
      (cd "$dir" && apt-get download -q xvfb >/dev/null && dpkg-deb -x xvfb_*.deb . && rm xvfb_*.deb)
    fi
    xvfb="$dir/usr/bin/Xvfb"
  fi
  displayfile=$(mktemp)
  "$xvfb" -displayfd 3 -screen 0 1280x900x24 -nolisten tcp 3>"$displayfile" 2>/dev/null &
  xpid=$!
  trap 'kill $xpid 2>/dev/null; rm -f "$displayfile"' EXIT
  while [ ! -s "$displayfile" ]; do sleep 0.1; done
  DISPLAY=:$(cat "$displayfile")
  export DISPLAY
fi

npx wdio run ./wdio.conf.mts "$@"
