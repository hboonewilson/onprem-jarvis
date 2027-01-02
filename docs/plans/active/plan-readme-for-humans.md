# Plan: a README a human reads first

Status: **active**, written 2026-12-30.

## Why

`README.md` is 261 lines. Two of them say what the project is. The other 259
are the quickstart, a cost table, a swap table, a troubleshooting table and
the bridge threat model. The page warns before it explains: the third
paragraph a reader meets says the quickstart does not work on macOS or
Windows, before the reader knows what the project does.

The page got that way honestly. The stranger test of 2026-12-10
([[findings-stranger-test-2026-12-10]]) found seven places a new reader stuck,
and most fixes became a warning paragraph in the README. One was fixed in the
product instead -- `pull_policy: never` in `compose.yaml` -- and that is the
pattern the rest should have followed.

The repository is public now ([[plan-open-source]]). The front page is the
first thing a stranger reads, and it is written for someone who has already
decided to install.

## Who the reader is

User direction, 2026-12-30: someone who likes open-source tools and does not
want to be locked to a vendor, and who wants a real-time spoken conversation
with an agent that collaborates in Obsidian, in the same folder structure
they already use.

Three consequences:

- **The pitch is the conversation and the vault, not the install.** What you
  can do comes before how to set it up.
- **"Not locked to a vendor" is a section, not a table row.** Every seam --
  agent, speech, client, machine -- is an environment variable, and that is a
  selling point for this reader.
- **Tailscale is described by what it gives, not by what it demands.** A
  private mesh network that reaches your own machine from anywhere in the
  world, with real HTTPS and no open port, no certificate and no reverse
  proxy. It is still required, and the page says so in one line.

## What moves

| From | To | Why |
| --- | --- | --- |
| `README.md` "Quickstart" (lines 7-204) | `docs/QUICKSTART.md` | A setup procedure, read once, by someone already convinced |
| `README.md` "Threat model" (lines 232-261) | `docs/design/design-bridge-trust-model.md` | A design decision; `docs/design/` holds one per decision |
| `README.md` "Shape of the system" | stays, shortened to a link | `ARCHITECTURE.md` §1 owns the diagram |

The two orphan HTML markers go. `<!-- BEGIN: quickstart -->` and
`<!-- BEGIN threat model (bridge) -->` are read by nothing: grep over the
tracked tree returns only the README's own four lines. They are the remains of
a sync that no longer exists.

## The pointers that break

No gate catches these, because each names `README.md`, which still exists.
They are instructions and must be true now, so this plan updates all five:

- `deploy/GPU-HOST-SETUP.md`, "`README.md` quickstart"
- `deploy/bridge/RUNBOOK.md` §0 and §1, twice
- `deploy/tracing/RUNBOOK.md`, "`README.md` has the reader create the root"
- `docs/onprem-jarvis/guide-openai-compatible.md` §6

`docs/onprem-jarvis/epic-voice-relay.md` story 7 claims the root `README.md`
names two tested speech backends. That is a record, so it keeps its date and
its wording; the new README names them anyway.

## Screenshots

The repository tracks no images at all. Recommended, in this order: the voice
page mid-reply on a phone, the Obsidian panel beside a note on a computer, and
the context tray with a note and a skill in it. Not added by this plan: they
have to be captured on the laptop, and the Pi is a dev server.

## Exit test

- A reader who knows nothing reaches "I want this" from the first screen,
  without meeting a platform warning first.
- `scripts/check.sh` passes, documentation gates included.
- No instruction anywhere sends a reader to a README section that moved.

## Related

- [[plan-open-source]] -- the publish this follows
- [[findings-stranger-test-2026-12-10]] -- where the quickstart stuck
