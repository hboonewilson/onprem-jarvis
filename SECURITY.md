# Security

## Reporting a vulnerability

Report privately, not in a public issue: open a
[GitHub security advisory](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
on this repository ("Security" → "Report a vulnerability"). Include what you
did, what happened, and the version or commit you were on. Expect an
acknowledgement within a week and a fix or a written decision within thirty
days. Please give us that window before disclosing publicly.

There is no bug bounty.

## Threat model

This is a single-user relay, and its security rests on the network boundary
rather than on its own authentication. The bridge assumes it is reachable only
over a Tailscale tailnet belonging to one person, fronted by `tailscale serve`
and nothing else: `tailscale serve` terminates TLS, supplies the identity
headers the bridge trusts, and ensures every connection has already been
authenticated and authorized by Tailscale before the bridge sees it. Putting
any other reverse proxy in front of the bridge — nginx, Caddy, Cloudflare, an
SSH tunnel, a port forward on a home router — breaks that assumption, because
the bridge has no way to tell a forged identity header from a real one and
will accept whatever it is given. The speech service is likewise expected to
be tailnet-only. Treat a bridge or speech port exposed to the public internet
as fully compromised: there is no second layer behind the tailnet.

## In scope

- Anything that lets a request that did not come through `tailscale serve`
  reach the bridge's or the speech service's privileged paths, or forge a
  caller identity.
- Escaping the configured file roots, or reading or writing files outside
  them, through the Files tab or any protocol message.
- Command, path or prompt injection that makes the agent backend or the
  gateway act outside what the configured backend allows.
- Unauthenticated denial of service: unbounded uploads, frames or histories
  that exhaust memory, disk or the GPU.
- Secrets — gateway tokens, backend API keys — leaking into logs, traces,
  protocol frames or error messages.
- Weaknesses in the pinned dependencies of the bridge image. The image is
  **not published anywhere**: `compose.yaml` builds `onprem-jarvis-bridge:local`
  from `deploy/bridge/Dockerfile` on your own machine, from a digest-pinned
  base and hash-pinned wheels (`requirements/bridge.lock`). So there is no
  registry to audit; the Dockerfile and the lock file are the surface.

## Out of scope

- Multi-user tenancy and per-user authorization. There is deliberately none:
  everyone on the tailnet is the owner. The allowlist is admission control,
  not a privilege boundary.
- Anything that requires an attacker already on the tailnet, or already with
  shell access to the host, unless it crosses one of the boundaries above.
- Deployments that front the bridge with something other than
  `tailscale serve`, or that expose it directly to the internet.
- Issues in Tailscale, Docker, the agent backend or the speech models
  themselves. Report those upstream.
