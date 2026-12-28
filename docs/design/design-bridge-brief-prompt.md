# Where the brief instruction lives

**Decision:** the bridge prefixes `VOICE_BRIEF_PROMPT` to every agent-bound
message. Decided 2026-10-14.

## The problem

A spoken reply costs about 0.077 s of synthesis per character (measured on
the GPU host). A reply written for a screen — Markdown, a code block, a file path —
is both slow to synthesize and unpleasant to hear. Keeping replies short is
therefore a product requirement, not a nicety.

The spec's Configuration table listed `VOICE_BRIEF_PROMPT` as a "system
instruction", which assumes a field to put it in. There isn't one: `chat.send`
in OpenClaw 2026.8.2 takes `sessionKey`, `message` and `idempotencyKey`, and
nothing else.

## Options considered

1. **The voice session's agent persona on the gateway.** The instruction lives
   outside this repo, in OpenClaw's own configuration. Nothing to send per
   turn, and no tokens spent repeating it.
2. **Prefixed to the message text.** The bridge owns the instruction, sends it
   with every turn, and a reader of this repo can see what the agent was told.

## Why prefixing won

Option 1 puts behavior this project depends on in a place this project does
not version, test or deploy. Someone editing a persona in OpenClaw for an
unrelated reason would silently change how Jarvis sounds, and nothing in this
repo would show why. It also cannot be turned off per deployment.

Prefixing keeps the instruction in the bridge's own `.env` (`.env.example`
documents it), under the same review as
everything else, and makes it visible in the gateway's own session history.
The cost is real but small: `DEFAULT_BRIEF_PROMPT` is 237 characters resent each
turn, against a `chat.send` that already carries the user's whole message.

## How it works

`Briefing` puts the prompt on each turn's `AgentRequest` as `brief`, separate
from the user's words, and each agent backend decides how it reaches its
agent. For OpenClaw, `onprem_jarvis.bridge.agent_openclaw.prefix_brief(prompt, text)`
returns the trimmed prompt, a blank line, then the message. The
OpenAI-compatible backend (`agent_openai`) has a system message, so it puts the
brief there instead. Two properties matter:

- **A blank prompt is an opt-out, not a mistake.** An unset `VOICE_BRIEF_PROMPT`
  means "use `DEFAULT_BRIEF_PROMPT`"; an empty one means "send nothing extra".
  `load_config` distinguishes the two by key presence, so they cannot be
  confused.
- **The prefix never reaches the browser.** The turn builds the request inside
  `_run_agent`, after the `transcript` frame has already been sent. The user
  sees what they said; the agent sees the instruction plus what they said.

## Consequences

- `MAX_SPOKEN_CHARS` stays with the speech service, where `text_prep` lives.
  It is a backstop against an agent that ignores the instruction, not the
  primary control. The two are deliberately in different services.
- The client protocol is unchanged. This is a bridge-internal decision.
- If OpenClaw later grows a system-prompt field on `chat.send`, moving to it is
  a change to one function and its tests.
