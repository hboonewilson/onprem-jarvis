# Bridge ↔ OpenClaw gateway: protocol as implemented

Implemented in `src/onprem_jarvis/bridge/gateway_*.py`.

**Source of these facts:** the compiled OpenClaw **2026.9.4** package installed
on the Pi (`~/.npm-global/lib/node_modules/openclaw/dist/`), read, not run.
The reference deployment ran **2026.8.2** when this was written, and 2026.10.4
by 2026-11-24, where `scripts/gateway-probe.py` found every required method and event. The bridge therefore asserts capabilities from
`hello-ok` at startup instead of trusting any of this by version. Where a fact
below matters at runtime, the code is tolerant of it being different.

## Transport and frames

- WebSocket at `ws://127.0.0.1:18789` — path `/`. This resolves the spec's
  "exact WebSocket path" open question. `http://` in `OPENCLAW_GATEWAY_URL` is
  normalized to `ws://`, as the official client does.
- Three frame kinds, closed objects on the server side:
  `{"type":"req","id","method","params"}`,
  `{"type":"res","id","ok","payload"?,"error"?}`,
  `{"type":"event","event","payload"?,"seq"?}`.
  Error shape: `{code, message, details?, retryable?, retryAfterMs?}`.
- Responses can arrive out of order; they are matched by `id`.
- **The bridge sends no `Origin` header.** It is a backend client.

## Handshake

1. Server sends `event connect.challenge {nonce, ts}` first. Token-only auth
   does not need the nonce, but the client waits for it anyway (as the official
   client does) and fails loudly if it never comes.
2. The first request must be `connect`, else the socket is closed.
3. `hello-ok` is the **payload of the `res`** to `connect`:
   `{type:"hello-ok", protocol, server:{version, connId}, features:{methods, events}, policy:{tickIntervalMs, maxPayload,…}, auth, snapshot}`.
4. The bridge requires methods `chat.send chat.abort chat.history
   sessions.subscribe sessions.messages.subscribe health` and events
   `chat agent` (`gateway_frames.REQUIRED_METHODS`, `REQUIRED_EVENTS`), and
   protocol 4. Anything missing → `GatewayCapabilityError` at startup, process
   exits 1.

`client.id: "gateway-client"` + `client.mode: "backend"`, on a direct loopback
connection with no browser `Origin` and the shared token, skips device pairing
and **keeps the requested scopes**. Other ids without a device identity may
have their scopes silently cleared to `[]`.

## The `tool-events` cap — what it actually does

With `caps: ["tool-events"]`, the connection that calls `chat.send` is
registered as a tool-event recipient for that run and receives tool steps as
**`agent` events** (`stream: "tool"`, `data: {phase, name, toolCallId, args |
partialResult | result}`). `session.tool` events go to `sessions.subscribe`
subscribers *excluding* those recipients. So the bridge listens for `agent`,
not `session.tool`. Without the cap and without a subscription: no tool
events, no error. The bridge reads **only `name` and `phase`** — args and
results are never parsed into anything that could reach the browser.

## Methods used

| Method | Params sent | Notes |
| --- | --- | --- |
| `sessions.subscribe` | `{}` | Once per connection, before anything else |
| `sessions.messages.subscribe` | `{key}` | Note **`key`**, not `sessionKey`. Once per session per connection, before the first `chat.send` |
| `chat.send` | `{sessionKey, message, idempotencyKey}` | Field is **`message`**, not `text`; unknown keys are rejected. `runId` in events = `idempotencyKey` |
| `chat.abort` | `{sessionKey, runId?}` | Returns `{ok, aborted, runIds}` |
| `chat.history` | `{sessionKey, limit}` | Returns `messages`, `inFlightRun?`, … |
| `health` | `{}` | Returns a health snapshot with `ok` |

## `chat` events and `seq` — where the spec is misleading

The spec says: track the highest accepted `payload.seq` per run, ignore lower
or repeated values, reload `chat.history` on a forward gap. Read literally,
that is wrong in three ways against the real gateway:

1. **`payload.seq` is the run's agent-event seq**, shared with tool and
   lifecycle streams, and deltas are coalesced by a pacing timer. So `chat`
   seqs **skip numbers in normal operation**. Treating every forward jump as
   loss would reload history on nearly every reply.
2. **Deltas are sent drop-if-slow**, so losing one is expected. But every delta
   carries `message` — the *cumulative* text so far — so the bridge rebuilds
   text from that snapshot and a dropped delta heals itself on the next one.
   `deltaText` is incremental; with `replace: true` it is the full replacement.
3. **A terminal frame shares its seq with the delta flushed just before it**,
   and a paced flush can arrive late carrying an *older* seq. "Ignore repeated
   seq" would drop the `final`.

What the bridge does instead (`gateway_runs.RunStream`):

- Deltas: drop only seqs **strictly lower** than the last accepted; repeats are
  harmless because text comes from the cumulative snapshot. If the snapshot no
  longer extends what was delivered (a `replace`), stop streaming deltas for
  that run — the client protocol has no "replace" frame — and let `reply.final` carry
  the authoritative text.
- Terminal states (`final`, `aborted`, `error`) are always accepted, once.
- `agent` tool events keep their own seq high-water mark.
- **Loss detection uses the frame-level `seq`** on `event` frames, which counts
  events per connection and is contiguous (it is what the official client uses
  for gap detection). A forward gap there, with runs in flight, triggers
  `chat.history`; if the run is no longer `inFlightRun`, its final was missed.
  The reply is the last assistant message **after the latest user message, and
  only if that user message contains the text this run sent**. Otherwise the
  streamed text so far, otherwise `RunFailed`. Taking the latest assistant
  message alone could return the previous turn's reply.

`final` carries the full text in `message.content[].text` and has no
`deltaText`; `message` is omitted when the reply is empty.

## Not done / not known

- No tick watchdog, and no retry of a retryable `connect` failure: both are in
  `docs/tech-debt.md`.
- The shapes of `chat.history` `messages` rows and `inFlightRun` are typed
  `unknown` in the schema; parsing is tolerant and falls back to streamed text.
  Unverified against a live history: that the stored user message contains
  the sent text verbatim (it is matched as a substring, to allow an envelope).
  If it does not, recovery always falls back to streamed text, never to an
  older reply.
- No system-prompt field exists on `chat.send`, so `VOICE_BRIEF_PROMPT` is
  prefixed to the message text instead. See `docs/design/design-bridge-brief-prompt.md`.