# Runbook: a laptop as an onprem-jarvis client

**Audience: whoever is at the laptop.** The GPU host does all the work; the
laptop only runs a browser. Nothing in this repo is installed on it. The
server side is `deploy/GPU-HOST-SETUP.md` — run its slices 1-2 first.

The commands below are macOS; on Linux or Windows use that platform's
Tailscale client and the equivalent `tailscale status` / `ping` invocations.

`gpu-host` below is a role, not a hostname: substitute the GPU host's own
tailnet name. `tailscale serve status` on that machine prints the exact URL.

| | |
| --- | --- |
| URL | `https://gpu-host.<tailnet>.ts.net` |
| Reaches the GPU host via | Tailscale, which also supplies the HTTPS certificate |
| Browser | Chrome first; Safari as a second check (see below) |
| Installs on the laptop | Tailscale only |

## 1. Get the laptop onto the tailnet

```zsh
brew install --cask tailscale     # or the App Store / tailscale.com/download
open -a Tailscale                 # sign in with the same account as the GPU host
```

Then confirm, in a terminal:

```zsh
/Applications/Tailscale.app/Contents/MacOS/Tailscale status | grep gpu-host
ping -c 3 gpu-host                # MagicDNS short name
```

If the short name does not resolve, MagicDNS is off: Tailscale admin console ->
**DNS** -> enable MagicDNS. A laptop that has been offline a long time may also
need re-authenticating from the menu bar icon.

### Tailnet prerequisites (once, in the admin console)

- **MagicDNS** on.
- **HTTPS Certificates** on. Without it `tailscale serve` on the GPU host
  cannot issue a certificate, the page is not a secure context, and the browser
  will refuse the microphone in slice 5. Text turns (slice 3) would still work.

## 2. Slices 3-5 from the browser

Wait until the GPU host's side reports the bridge is up and `tailscale serve`
is running (`GPU-HOST-SETUP.md` §3), then open the URL in Chrome. Work through
slices 3, 4 and 5 of `deploy/GPU-HOST-SETUP.md`; their pass criteria are
there. Also check the page loads with a valid padlock (no certificate warning).

If the page loads but every message fails, read the GPU host's bridge log for
`bridge.server.origin.rejected` or `bridge.server.user.rejected`, and fix the
allowlist there (`deploy/bridge/RUNBOOK.md` section 5).

If Chrome never asks for the mic, check the padlock first: no HTTPS means no
microphone, by browser rule. Then check the operating system's own microphone
permission for Chrome (on macOS, System Settings -> Privacy & Security ->
Microphone).

## Safari

Run slices 3-5 once more in Safari. The reply audio is Ogg/Opus, and the spec
flags Safari's Ogg support as recent and patchy, so a silent reply in Safari
while Chrome works is a real finding, not user error. Safari also records in
a different format from Chrome; note the MIME type the transcript line reports.

## Reporting back

Record results in `web/README.md` § *Manual exit test*. For each slice: pass/fail, which browser, and anything
odd. Worth noting even on a pass:

- the MIME type each browser reports when recording
- time from Send to first audio
- whether Safari plays the reply
