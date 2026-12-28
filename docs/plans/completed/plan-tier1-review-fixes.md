# Plan: tier-1 fixes from the v0.1 code review

Status: **done** (2026-10-15). Branch `fix/tier1-review`.

Three review passes over v0.1 ranked five findings must-fix before daily use.

| # | Finding | Fix |
| --- | --- | --- |
| 1 | `/ws` had no client authentication, and the agent behind it has shell tools | `Origin` required and same-origin; `Tailscale-User-Login` must be in `BRIDGE_ALLOWED_USERS` (required, casefolded) |
| 2 | Redaction patterns backtracked quadratically on the event loop (4.7 s for 10k `-`) | Anchored to the start of a name, names bounded at 64 characters: a million characters in 0.10-0.17 s |
| 3 | Redaction ran per delta, so a secret split across deltas leaked, and TTS spoke unredacted text | `StreamRedactor` redacts the accumulated reply and releases only the stable prefix; redact before synthesis |
| 4 | The gateway handshake had no deadline | One `asyncio.timeout` around challenge and response, naming the stage that stalled |
| 5 | The gateway read loop died silently on unexpected errors | Any reader failure closes the transport, logs `bridge.gateway.reader.failed`, and the client reconnects |

## Evidence for finding 1

Through `tailscale serve` on the bridge's host, every proxied request carries
`Tailscale-User-Login`, and a client-supplied value is **replaced** with the
real identity, so the header cannot be forged through the tailnet. Residual
risk (in `docs/tech-debt.md`): a process on the bridge's own host can reach
`127.0.0.1:8080` and forge it, but it could already read the gateway token.

## Gotchas

- **The last word of a reply arrives with `reply.final`:** the stream
  redactor releases text only up to its last whitespace. It also holds an
  unterminated private key block, and stops streaming past 8,000 characters.
- Secret names longer than 64 characters before the secret word are no longer
  matched.
- Rejections never log the login.
- `BRIDGE_ALLOWED_USERS` is required: without it the bridge exits with
  `bridge.config.invalid`.
- Same-origin is relaxed only by the opt-in `BRIDGE_ALLOWED_ORIGINS` (added
  for the Obsidian plug-in).
