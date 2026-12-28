# Speech client modes

**Decision, 2026-11-04 (open-source slice 3).** The bridge is no longer bound
to this project's own speech service. `SPEECH_CLIENT` picks one of three
clients behind one seam, as `AGENT_BACKEND` already does for agents
(`docs/onprem-jarvis/guide-openai-compatible.md` explains the agent side; this
file is its speech counterpart).

| `SPEECH_CLIENT` | Hears | Speaks | Needs |
| --- | --- | --- | --- |
| `jarvis` (default) | `STT_URL` | `TTS_URL` and its `/segments` route | this project's speech service |
| `openai` | `{base}/audio/transcriptions` | `{base}/audio/speech` | any OpenAI-compatible speech server, e.g. Speaches |
| `none` | nothing | nothing | nothing |

## The seam

`bridge/speech.py` defines `SpeechBackend`: `capabilities`, `transcribe` and
`synthesize_segments`. `bridge/speech_factory.py` builds the one
`SPEECH_CLIENT` names and logs it with its capabilities. The turn sees only
`turn_ports.TurnSpeech`, the slice it needs, exactly as it sees `TurnAgent`
rather than `AgentBackend`.

```mermaid
flowchart LR
    T["turn_steps<br/>(TurnSpeech)"] --> F["speech_factory<br/>SPEECH_CLIENT"]
    F --> J["speech_client<br/>jarvis"]
    F --> O["speech_openai<br/>openai"]
    F --> N["speech_none<br/>none"]
    J -->|"/segments, else one file"| S["this project's speech service"]
    O -->|"one sentence per request"| P["OpenAI-compatible server"]
```

Every client declares `SpeechCapabilities(transcription, synthesis)`, so a
caller asks what this bridge can do instead of which client it configured.
Nothing in front of the seam special-cases a mode: a client that cannot speak
yields no segments, and the turn ends `silent` on the path that already
existed for a reply with nothing speakable.

## Why `openai` splits sentences on the bridge

Early playback is the point of `/segments`: the page starts on sentence one
while the rest renders (`design-speech-http-api.md`). No OpenAI-compatible
server has that route — `POST /v1/audio/speech` renders the whole input and
answers with one file — so the bridge does the work itself:

1. `core.text_prep.prepare_for_speech` strips what is written for a screen
   (Markdown, code, tables, paths, links) and applies
   `SPEECH_OPENAI_MAX_SPOKEN_CHARS`. The jarvis service does this itself; such
   a server does not, so the bridge must, or URLs and code get read aloud.
2. `core.text_prep.split_sentences` cuts the result into sentences.
3. Each sentence is one request, yielded as its audio arrives.

`text_prep` moved from `onprem_jarvis.speech` to `onprem_jarvis.core` for this: both
deployables need it and `bridge` must not import `speech`
(`ARCHITECTURE.md` §3). It is the same code, so what the two modes say aloud
stays the same.

`response_format` is always `opus`: the page plays Ogg/Opus and nothing else.
A server that labels its body something other than `audio/*` is believed and
the content type logged as a warning, because labelling varies; an empty body
is a failure.

## What `jarvis` mode kept

It is in production use, so its behaviour is byte-for-byte what it was: the
same `{text, voice}` body, the same `/segments`-then-whole-file fallback, the
same errors and the same logs. `tests/unit/bridge/test_speech_jarvis_contract.py`
pins that contract, including that the OpenAI fields are *not* sent, and was
written before the refactor.

## Settings

```bash
SPEECH_CLIENT=jarvis                  # jarvis | openai | none
# jarvis:
STT_URL=http://127.0.0.1:8090/v1/audio/transcriptions
TTS_URL=http://127.0.0.1:8090/v1/audio/speech
#SPEECH_API_TOKEN=                    # when the service is reached over the tailnet
# openai:
SPEECH_OPENAI_BASE_URL=http://127.0.0.1:8000/v1   # the API root, not /audio/speech
SPEECH_OPENAI_TTS_MODEL=speaches-ai/Kokoro-82M-v1.0-ONNX
SPEECH_OPENAI_STT_MODEL=Systran/faster-whisper-small
#SPEECH_OPENAI_API_KEY=               # hosted servers only; redacted everywhere
#SPEECH_OPENAI_MAX_SPOKEN_CHARS=400
# both:
TTS_VOICE=Aiden                       # a name the chosen server knows (Speaches: af_heart)
```

`STT_URL` and `TTS_URL` are required only for `jarvis`; `SPEECH_CLIENT=none`
needs neither, and a voice turn then fails with `stt_failed` saying which
setting to change. The speech server's key is a redaction literal, like the
gateway and chat-server keys.

## Open

- **Untested live** at the time of writing: a real Speaches server, and
  whether `TTS_VOICE` suits both a Qwen voice name and a Kokoro one in the
  same `.env`.
- **No startup check.** The agent's `openai` backend calls `GET /models` at
  startup; the speech client does not yet, so a wrong model name is found out
  on the first turn.

Closed since: `.env.example`, the bridge's own example at the repository root,
documented only the jarvis settings when this was written. It now carries the
`SPEECH_CLIENT=openai` block as well, so that item is done.
