# Guide: OpenAI-compatible, from zero to Jarvis

**Status: current. Written 2026-10-21 for the agent backend; checked against
the code 2026-12-01.** A start-to-finish explanation: what the "OpenAI chat
format" is, why so much software speaks it, and how Jarvis was changed to
speak it too (open-source slice 2, branch `feat/openai-agent`). Speech
followed in slice 3, finished 2026-11-04: `SPEECH_CLIENT=openai` is now a
shipped mode, not future work, and part 5 and part 11 below say what it does.
Parent: [[plan-open-source]]. Read in order; each part builds on the last.

1. [The idea in one paragraph](#1-the-idea-in-one-paragraph)
2. [The chat format, by hand](#2-the-chat-format-by-hand)
3. [Streaming](#3-streaming)
4. [Memory is your job](#4-memory-is-your-job)
5. [The rest of the API surface](#5-the-rest-of-the-api-surface)
6. [Who speaks it](#6-who-speaks-it)
7. [How Jarvis worked before](#7-how-jarvis-worked-before)
8. [What we changed](#8-what-we-changed)
9. [Running it](#9-running-it)
10. [How it was tested](#10-how-it-was-tested)
11. [Limits and what comes next](#11-limits-and-what-comes-next)
12. [Glossary](#12-glossary)

---

## 1. The idea in one paragraph

OpenAI published a simple HTTP API for chatting with a model: send a list of
messages, get the next message back. It became the de facto standard. Today
almost every model server, local or hosted, offers the same endpoint with the
same JSON, so a program written against it can switch models by changing
**three settings**: a base URL, a model name and (for hosted services) an API
key. "OpenAI-compatible" means "speaks that same HTTP and JSON", not "uses
OpenAI". When Jarvis speaks it, anyone can run Jarvis against whatever model
they already have.

## 2. The chat format, by hand

One endpoint does the work: **`POST {base_url}/chat/completions`**. The base
URL usually ends in `/v1`, e.g. `http://127.0.0.1:11434/v1` for Ollama.

### The request

```json
{
  "model": "qwen2.5:7b",
  "messages": [
    {"role": "system", "content": "You are Jarvis. Answer in 1-3 short sentences."},
    {"role": "user", "content": "What is the capital of France?"}
  ]
}
```

Hosted services also want a header: `Authorization: Bearer <api key>`.
Local servers usually need none.

**`messages` is the whole conversation, oldest first.** Each has a `role`:

| Role | Who | Used for |
| --- | --- | --- |
| `system` | You, the developer | Standing instructions: persona, tone, length. Usually first |
| `user` | The person | What they said |
| `assistant` | The model | Its earlier replies, sent back so it knows what it said |
| `tool` | Your code | A tool's result, when the model asked to call one (Jarvis does not use tools here) |

Optional fields tune the answer: `temperature` (randomness), `max_tokens`
(length cap), `stop`, `tools`, and more. Jarvis sends none of them, so each
server's defaults apply.

### The response

```json
{
  "id": "chatcmpl-123",
  "object": "chat.completion",
  "model": "qwen2.5:7b",
  "choices": [
    {
      "index": 0,
      "message": {"role": "assistant", "content": "The capital of France is Paris."},
      "finish_reason": "stop"
    }
  ],
  "usage": {"prompt_tokens": 31, "completion_tokens": 8, "total_tokens": 39}
}
```

- The reply is `choices[0].message.content`.
- `finish_reason` says why it stopped: `stop` (finished), `length` (hit the
  cap), `tool_calls` (wants a tool), `content_filter` (refused).
- `usage` counts tokens, the unit hosted services bill by.

### Errors

A failed request has an HTTP status and a body like:

```json
{"error": {"message": "model 'qwen2.5:7b' not found", "type": "invalid_request_error", "code": null}}
```

The statuses you meet: `400` (bad request), `401`/`403` (bad or missing key),
`404` (unknown model or path), `429` (rate limited), `5xx` (server trouble).

### Try it

```bash
curl -s http://127.0.0.1:11434/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model": "llama3.2:1b", "messages": [{"role": "user", "content": "Say hi in three words."}]}'
```

## 3. Streaming

Waiting for the whole reply is slow for a voice assistant: the first words
could already be on screen, and the first sentence already being spoken. Add
**`"stream": true`** and the server answers with **server-sent events**
(SSE): a long-lived HTTP response, one line per piece, each starting `data:`.

```text
data: {"choices":[{"delta":{"role":"assistant","content":""},"finish_reason":null}]}

data: {"choices":[{"delta":{"content":"The capital"},"finish_reason":null}]}

data: {"choices":[{"delta":{"content":" of France is Paris."},"finish_reason":null}]}

data: {"choices":[{"delta":{},"finish_reason":"stop"}]}

data: [DONE]
```

- Each **chunk** carries a `delta`: the *new* text only. Join them to get the
  reply.
- The last chunk with content is followed by one with a `finish_reason`, then
  the literal line **`data: [DONE]`**.
- Blank lines separate events. Lines starting `:` are comments (keep-alives).
  Some servers add `event:` lines. Readers skip all of these.
- Some servers send a final chunk with an empty `choices` list and a `usage`
  count. Readers skip that too.
- An error can arrive *inside* a stream that started fine:
  `data: {"error": {...}}`.

```bash
curl -sN http://127.0.0.1:11434/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model": "llama3.2:1b", "stream": true, "messages": [{"role": "user", "content": "Count to five."}]}'
```

## 4. Memory is your job

**The endpoint is stateless.** The server forgets everything between
requests. A "conversation" exists only because the client sends the earlier
messages again each time:

```json
"messages": [
  {"role": "system", "content": "You are Jarvis…"},
  {"role": "user", "content": "My name is Sam."},
  {"role": "assistant", "content": "Nice to meet you, Sam."},
  {"role": "user", "content": "What is my name?"}
]
```

Three consequences:

- **The client decides what the model remembers.** Dropping old messages makes
  it forget them.
- **Every request grows.** Models have a *context window* (how many tokens
  they can read at once), and hosted services bill for every token sent, so
  clients cap the history.
- **Starting over is free:** send no history.

This is the biggest difference from OpenClaw, which keeps the conversation
itself (part 7).

## 5. The rest of the API surface

| Endpoint | What | Jarvis uses it for |
| --- | --- | --- |
| `GET /v1/models` | `{"object": "list", "data": [{"id": "qwen2.5:7b", …}]}`: what this server serves | The startup check and readiness |
| `POST /v1/chat/completions` | Chat, above | Every turn |
| `POST /v1/audio/transcriptions` | Speech to text: multipart `file` + `model`, answers `{"text": …}` | Already matches; `SPEECH_CLIENT=openai` sends `SPEECH_OPENAI_STT_MODEL`, and our own service ignores `model` |
| `POST /v1/audio/speech` | Text to speech: `{model, input, voice, response_format}`, answers one audio file | `SPEECH_CLIENT=openai` sends all four (`response_format: "opus"`); `SPEECH_CLIENT=jarvis` sends this project's own `text` and `voice` instead |
| `POST /v1/responses` | OpenAI's newer, stateful API | Not used. "OpenAI-compatible" in the wider world means chat completions |

Jarvis also has one endpoint of its own with no OpenAI equivalent:
**`POST /v1/audio/speech/segments`**, which streams speech a sentence at a
time so playback starts early (`docs/design/design-speech-http-api.md`).

## 6. Who speaks it

Usual base URLs. Check each provider's docs; they change.

| Kind | Server | `OPENAI_BASE_URL` | Key |
| --- | --- | --- | --- |
| Local | Ollama | `http://127.0.0.1:11434/v1` | none |
| Local | llama.cpp `llama-server` | `http://127.0.0.1:8080/v1` | none |
| Local | LM Studio | `http://127.0.0.1:1234/v1` | none |
| Local | vLLM | `http://127.0.0.1:8000/v1` | optional |
| Local | Hermes Agent (Nous Research), run as its own API server | its gateway's `/v1` URL | none |
| Hosted | OpenAI | `https://api.openai.com/v1` | yes |
| Hosted | OpenRouter (many vendors' models behind one key) | `https://openrouter.ai/api/v1` | yes |
| Hosted | Groq, Together, Mistral, DeepSeek… | their `/v1` URL | yes |
| Compatibility endpoints | Anthropic, Google Gemini | their OpenAI-compatible URL | yes |

**Hermes Agent is a configuration, not a backend.** It serves an
OpenAI-compatible API of its own, so `AGENT_BACKEND=openai` and its URL are
the whole of it; there is no `agent_hermes.py` and there should not be one.
**We have not run it** (2026-11-23): the row is read from its documentation,
and its port and flags are its to change. Report what it took if you get there
first.

**Local vs hosted is a privacy choice, not a code change.** With a local
server nothing leaves your network. With a hosted one, every turn's words go
to that provider.

**Hosted voice.** The speech routes above take the same deal:
`SPEECH_CLIENT=openai` with `SPEECH_OPENAI_API_KEY` is how a reader with no
GPU gets a voice. Two limits to know first. The page plays Ogg/Opus only,
because the bridge asks for `response_format: "opus"`, so a server that will
not encode Opus needs something in front of it. And one base URL serves both
transcription and synthesis, so two providers cannot be mixed today. A service
whose API is not these two routes -- ElevenLabs, whose own API is
`/v1/text-to-speech/{voice_id}` -- therefore needs a gateway such as LiteLLM
in front, and is not something this project adapts to itself.

## 7. How Jarvis worked before

Jarvis's **bridge** sits between the phone and everything else: it takes a
turn from the page, gets it transcribed, asks the agent, and has the reply
spoken (`docs/design/design-client-protocol.md` is the page's side).

Until slice 1 the agent was always **OpenClaw**, reached over a WebSocket
gateway:

- `chat.send` carries one message into a **session the gateway keeps**. The
  bridge never sent history: OpenClaw remembered.
- OpenClaw has **skills** and can **open files**, so the context tray works.
- There is no system-prompt field, so the brief instruction ("answer in 1-3
  short sentences…") is **prefixed to the user's message**.

**Slice 1 (2026-10-20) put a seam in front of it:** `bridge/agent.py` defines
an `AgentBackend` (start, health, send, abort, capabilities), and OpenClaw
became one adapter behind it, chosen by `AGENT_BACKEND`. A backend receives
the turn as parts (the words, the brief prompt, skills, files), not finished
text, so each one can shape it its own way. An `echo` backend proved the seam.

## 8. What we changed

Slice 2 adds `AGENT_BACKEND=openai`: one more adapter behind the same seam.
Nothing in front of it changed; the page cannot tell which backend answered.

```mermaid
sequenceDiagram
    participant Page as Phone page
    participant Bridge
    participant Speech as Speech service
    participant LLM as Chat server

    Page->>Bridge: turn.begin + recording
    Bridge->>Speech: POST /v1/audio/transcriptions
    Speech-->>Bridge: {"text": "..."}
    Bridge->>LLM: POST /v1/chat/completions (stream: true)<br/>system + recent exchanges + this turn
    LLM-->>Bridge: data: {delta} ... data: [DONE]
    Bridge-->>Page: reply.delta ... reply.final
    Bridge->>Speech: POST /v1/audio/speech/segments
    Speech-->>Bridge: sentence audio, one at a time
    Bridge-->>Page: tts.chunk frames
```

### Where the code is

| File | What |
| --- | --- |
| `bridge/agent_openai.py` | `OpenAIAgent`: the startup check, health, the conversation memory, the request |
| `bridge/agent_openai_stream.py` | Reading the SSE stream into the seam's events; the `<think>` filter; abort |
| `bridge/config_agents.py` | `OpenAISettings` and parsing the `OPENAI_*` variables (with OpenClaw's) |
| `bridge/agent_factory.py` | Builds the backend `AGENT_BACKEND` names; feeds the memory from the history |
| `tests/unit/bridge/test_agent_openai*.py` | Every behaviour below, against a fake chat server |

### The decisions, one by one

**The bridge keeps the memory** (part 4). The backend holds each session's
exchanges (what the user said, what the model answered) and sends the last
`OPENAI_HISTORY_TURNS` (default 20) with every turn. Two details make it
behave like OpenClaw did:

- **End session still means a new conversation.** The bridge already rotates
  the session key on End session (`openai` becomes `openai-20261021-120000`);
  memory is keyed on it, so a new key starts empty.
- **A restart does not forget.** The first time a session key is used, its
  memory is seeded from the bridge's turn history (the SQLite store behind
  Past sessions), keeping only answered turns. So the history store was the
  memory all along; nothing new is saved.

Failed and interrupted replies are not remembered, so a half-answer never
confuses the next turn.

**The brief prompt becomes the system message**, which is what the `system`
role is for (part 2). It follows a short persona, `OPENAI_SYSTEM_PROMPT`,
default *"You are {name}, a helpful assistant the user talks to by voice."*,
where `{name}` is `BRIDGE_NAME`. Without it a raw model introduces itself by
its own name.

**Streaming maps onto the events the bridge already had.** Each `delta`
becomes a `ReplyDelta` (streamed to the page as `reply.delta`); `[DONE]`
becomes one `ReplyFinal` with the whole text. A stream that is cut off
(no `[DONE]`, or no `finish_reason`) still delivers the text it had; a
missing `finish_reason` is logged as a warning.

**Thinking is dropped.** Reasoning models (DeepSeek-R1, Qwen3 and others) may
open their reply with `<think>…</think>`. Nobody wants that read aloud, so a
small filter holds text back only while it could still be the start of such a
block, then passes everything after it. It works even when the tag is split
across chunks.

**Abort is immediate.** Interrupt sets a flag the stream reader races against
each next line, so a reply waiting on a slow model stops at once and the HTTP
stream is closed.

**Failures become the errors the page already shows:**

| What happened | Becomes | The page says |
| --- | --- | --- |
| The server answered 4xx/5xx | `RunFailed(http_<status>)`, with the server's message logged | "The agent failed (http_404). Try again." |
| `data: {"error": …}` mid-stream | `RunFailed(stream_error)` | same |
| Only whitespace came back | `RunFailed(empty)` | same |
| Unreachable, or the stream broke | `AgentError` | "The agent is unreachable. Try again." |
| 120 s without a chunk | `OperationTimeoutError` | same |

**The bridge checks the server at startup.** It calls `GET /models`. An
unreachable server, a rejected key, or a model the server does not list stops
the bridge with a message naming the setting to fix, and the served models.
A server with no `/models` route is trusted, with a warning. Readiness (the
page's "Starting up…") uses the same call.

**The API key is a secret like the others:** kept out of the config's
`repr`, and on the redaction list so it can never reach the page or a log.

**No skills, no files.** Plain chat servers have neither, so this backend
declares no capabilities and the bridge sends no attachments. The page hides
the Skills and Files tabs for such a backend (slice 4, done 2026-11-04).

## 9. Running it

In the bridge's `.env` (`.env.example` at the repository root documents each):

```bash
AGENT_BACKEND=openai
OPENAI_BASE_URL=http://127.0.0.1:11434/v1   # the API root, not .../chat/completions
OPENAI_MODEL=qwen2.5:7b                     # a name the server lists at /models
#OPENAI_API_KEY=                            # hosted services only
#OPENAI_SYSTEM_PROMPT=                      # unset: the default persona; blank: none
#OPENAI_HISTORY_TURNS=20                    # 0-200
```

Then rebuild the bridge from the repository root, where `compose.yaml` and
`.env` sit side by side (`docker compose up -d --build`).
The bridge uses host networking, so `127.0.0.1` is the host's own Ollama.

Picking a model is a trade: a small one (`llama3.2:1b`) answers in a second
or two on a CPU but gets things wrong; a 7B-14B model on a GPU is far better.
On the GPU host the GPU is mostly taken by the speech worker, so a large local
model there competes with it for memory (part 10).

## 10. How it was tested

- **Unit tests** (`tests/unit/bridge/test_agent_openai*.py`) run the backend
  against a fake chat server built on `httpx.MockTransport`: streaming,
  memory, thinking, every failure, abort while waiting, the startup check.
- **An in-process end-to-end test** (`test_end_to_end.py`) runs two voice
  turns through the real bridge components and checks the second carried the
  first.
- **Live, on the GPU host, 2026-10-21.** A second bridge from the worktree on port
  8095, with its own state directory, so the phone's bridge and its session
  were never touched; real Whisper and Qwen speech. The model was
  `llama3.2:1b` on **a private CPU-only Ollama** on port 11435, reading the
  system Ollama's model files, so the speech worker's GPU memory was left
  alone:

  ```bash
  OLLAMA_HOST=127.0.0.1:11435 OLLAMA_MODELS=/usr/share/ollama/.ollama/models \
    CUDA_VISIBLE_DEVICES= OLLAMA_LLM_LIBRARY=cpu ollama serve
  ```

  Results: a voice turn (*"What is the capital of France?"* → *"The capital of
  France is Paris."*, first text 3.9 s, first audio 5.6 s); a follow-up that
  remembered it; and, after restarting the bridge, *"Which city did your first
  answer name?"* → *"Paris"*, from the seeded memory.

## 11. Limits and what comes next

- **Hosted services are untested.** The request and the stream are standard,
  so they should work; what varies is the edges.
- **The startup check can be too strict.** Some providers list model ids in
  another form (Gemini's compatibility endpoint is reported to prefix
  `models/`), which the check would refuse though the chat call would work.
  Planned: warn instead of refusing when the model is not listed.
- **Azure OpenAI** uses a different URL scheme and key header; not supported.
- **History is capped by count, not tokens.** 20 exchanges suits short spoken
  turns; a model with a small context window may need fewer.
- **Speech the same way: done** (slice 3, 2026-11-04). The bridge's speech
  client speaks OpenAI's audio API as well — `input` and `model`,
  `response_format: "opus"`, sentence splitting on the bridge because such a
  server has no segments route — so any OpenAI-compatible speech server
  (Speaches, for example) can replace the GPU service. Set it with
  `SPEECH_CLIENT=openai` and the `SPEECH_OPENAI_*` block in `.env.example`;
  `docs/design/design-speech-client-modes.md` is the design.
- **The quickstart is done too** (slice 5, 2026-11-04): Ollama plus a CPU
  speech server in one `docker compose --profile local up`, and an echo agent
  with a stub speech service in `--profile demo`. The root `README.md` has
  the path.

## 12. Glossary

| Term | Meaning |
| --- | --- |
| **Base URL** | The API root every path is added to, e.g. `http://127.0.0.1:11434/v1` |
| **Chat completion** | One request-and-reply on `/chat/completions` |
| **Chunk / delta** | One streamed piece of a reply, and the new text it carries |
| **Context window** | How many tokens a model can read at once: system message, history and the new turn together |
| **SSE** | Server-sent events: an HTTP response that stays open and sends `data:` lines |
| **Stateless** | The server keeps nothing between requests; the client resends the conversation |
| **System message** | Standing instructions from the developer, role `system` |
| **Token** | The unit models read, write and bill by; roughly three-quarters of a word |
| **Agent seam** | `bridge/agent.py`: the one interface every agent backend implements |
| **Session key** | The bridge's name for the current conversation; End session makes a new one |
