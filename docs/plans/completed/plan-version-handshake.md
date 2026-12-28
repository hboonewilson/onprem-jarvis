# Plan: a version mismatch that says so

Status: **done** (2026-10-19). Branch `fix/version-handshake`, merged
(`54337c9`).

## The failure

On 2026-10-19 the Pi's page was a cached v8 bundle and its bridge had been
rebuilt to v10. For 36 minutes the bridge logged a generic
`bridge.session.frame.rejected` (`code:"protocol"`) every ~30 s, and nothing
told the user to reload. Three defects:

1. **The friendly version error was unreachable.** `_Envelope.v` is a
   `Literal`, so a stale frame failed envelope validation inside `parse()`
   before `_hello` could say "Reload the page". The unit test sent envelope
   `v:10` with payload `v:2`, which no real page produces.
2. **The rejection did not log its reason.**
3. **A stale page could not be told anything.** The page's own guard rejected
   every newer frame, including the error explaining the mismatch.

## What shipped

| Where | Change |
| --- | --- |
| `core/exceptions.py` | `ProtocolVersionError(ProtocolError)`, carrying the peer's version |
| `protocol/codec.py` | `parse` raises it when the declared `v` is not ours, looked up only after validation fails |
| `bridge/session.py` | Rejects as `code:"version"`, logs `peer_version` and the reason |
| `web/core/wire.js`, `transport.js` | A mismatch throws `ProtocolVersionError`; the transport calls `onStale(theirVersion)` |
| the page | Reloads **once**, and only when the bridge is newer |

## Decision log

- **Detect on the failure path** rather than loosening the envelope to `int`:
  a mismatched frame must still never reach a handler.
- **Reload automatically on a newer bridge.** A banner needs a tap on a phone
  that is usually locked.
- **Never reload when the bridge is older:** the reload fetches the same
  stale bundle and loops. The bridge needs the pull.
- **`PROTOCOL_VERSION` unchanged:** nothing on the wire changed.
- Payload `v` is still checked in `_hello`, for a hand-written client whose
  envelope and payload disagree.

## Gotchas

- **Two agents split `messages.py` on the same day** under two names
  (`framing.py` here, `codec.py` on main), both for the 300-line limit.
  `codec.py` was kept. Say so before starting work that will cross a limit.
- `parse`'s `except ValueError` was dead: pydantic's `ValidationError` is a
  `ValueError` and is caught first. Removed.
- `"v": true` must be refused as a broken frame: `bool` is an `int` in
  Python, so it would read as "peer speaks version 1".
