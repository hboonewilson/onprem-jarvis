# Install the GPU speech backend

**Audience: someone with a CUDA box and an empty home directory.** This builds
the speech install that `onprem_jarvis.speech` drives: a directory holding an
interpreter with torch, the two model checkpoints, the four frozen scripts, and
the GPU lock. Nothing here is specific to one machine.

It is **optional**. The bridge speaks to three speech backends
(`SPEECH_CLIENT`), and two of them need no GPU: an OpenAI-compatible server
such as Speaches on CPU, or `none` for text only. Read
`docs/onprem-jarvis/guide-openai-compatible.md` first if you do not want to run
models yourself. Install this one when you want the local GPU path: Whisper
large-v3-turbo for transcription and Qwen3-TTS for the spoken reply, with both
models resident so a turn costs no model load.

When this is done, `deploy/speech/RUNBOOK.md` takes over: it installs the
service, runs the exit test and holds the troubleshooting table. That runbook
assumes the install this document creates.

## What it requires

| | |
| --- | --- |
| OS | Linux. The scripts serialize the GPU with `fcntl.flock`, which is why there is no macOS or Windows path |
| GPU | One NVIDIA card, **8 GB of VRAM or more**. Both models resident peak at about 6.4 GiB |
| Driver | New enough for the CUDA runtime that the pinned torch wheel carries. `nvidia-smi` must work as the account that will own the install |
| Python | 3.12, with `venv` available, plus `uv` if you want the commands below verbatim |
| Disk | Allow about 20 GB. The finished install measured 10 GB (6.1 GB of interpreter, 4.0 GB of checkpoints), and the downloads need room beside it |
| Codecs | FFmpeg with libopus, for the surrounding tooling. The scripts themselves encode Opus through PyAV |

One account owns the whole install: the directory, the models and the lock. The
speech service runs as that account (`deploy/speech/RUNBOOK.md` §2 installs it
as a systemd **user** unit, no sudo).

Anything else of yours on that card shares it. Two Whisper loads on an 8 GB
card is an out-of-memory error, not a slowdown.

## 1. The directory, and the four scripts

The install lives in a directory of your choosing. The service defaults to
`$HOME/voice_models` and `SPEECH_VOICE_MODELS_DIR` overrides it, so pick a path
and keep it in one shell variable while you work:

```bash
export VOICE_MODELS="$HOME/voice_models"      # any absolute path you like
export JARVIS_CHECKOUT=/absolute/path/to/onprem-jarvis   # where you cloned it
mkdir -p "$VOICE_MODELS/models" "$VOICE_MODELS/artifacts"
```

Copy all four scripts out of the repository and check the copy:

```bash
cd "$VOICE_MODELS"
cp "$JARVIS_CHECKOUT"/reference/voice_models/*.py .
cp "$JARVIS_CHECKOUT"/reference/voice_models/SHA256SUMS .
sha256sum -c SHA256SUMS          # four lines, each OK
```

- `transcribe_opus.py` — Whisper, and the `gpu_lock` and `decode_audio` the
  worker imports
- `tts_to_opus.py` — Qwen, and the `MODEL` path and `wav_to_opus` it imports
- `render_longform_opus.py` — the text splitters it imports
- `combined_vram_benchmark.py` — the co-residency proof, run once in step 4

All four, even though the worker imports only three: the fourth is how you find
out whether this card can hold both models before you debug a service. The
resident worker puts this directory on `sys.path` and imports from these files
by name, so a copy that differs is a service that fails at import time. Keep
`SHA256SUMS` beside them; `sha256sum -c` after any upgrade is the check that
the copy is still faithful.

**Never edit these four files.** They are byte-frozen in the repository
(`ARCHITECTURE.md` §2) because the service depends on their internals.

## 2. The interpreter

The service's own virtualenv has no torch. The models load in this second
interpreter, which the service calls and which this install owns:

```bash
cd "$VOICE_MODELS"
uv venv --python python3.12 .venv
uv pip install --python .venv/bin/python \
  -r "$JARVIS_CHECKOUT/reference/voice_models/requirements-reference.txt"
uv pip install --python .venv/bin/python pytest "huggingface_hub[cli]"
```

`requirements-reference.txt` pins the versions the measured environment used,
torch 2.14.0 and `qwen-tts` 0.1.1 among them. It pins those eight packages and
nothing beneath them, so everything they depend on resolves to whatever is
current on the day you install. An install made on 2026-11-25 differed from
the October one in dozens of those and passed the exit test all the same.

`uv` prints one warning here, and the install still succeeds:
``warning: `av==18.1.0` is yanked``, with a reason about decoding audio with
custom channel layouts. The pin is the version that was measured, and nothing
newer has been run against these scripts. `pytest` is there so the worker's
torch-side tests can run under this interpreter (`ARCHITECTURE.md` §5), and
`huggingface_hub` for the next step.

Confirm torch sees the card before downloading several gigabytes:

```bash
.venv/bin/python -c 'import torch; print(torch.__version__, torch.cuda.get_device_name(0))'
```

A `torch.cuda` failure here is a driver problem, not a project problem. Fix it
before going on.

## 3. The checkpoints

Two downloads, from Hugging Face. **Neither is redistributed by this
repository**, and the directory names are not yours to choose: the frozen
scripts resolve `models/<name>` under their own directory and exit if it is
absent.

```bash
cd "$VOICE_MODELS"
.venv/bin/hf download openai/whisper-large-v3-turbo \
  --local-dir models/whisper-large-v3-turbo
.venv/bin/hf download Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice \
  --local-dir models/Qwen3-TTS-12Hz-0.6B-CustomVoice
```

Both repository ids, and both licenses below, were confirmed on the model
pages on 2026-11-23, with `hf download --local-dir` current in the
`huggingface_hub` documentation on the same day. Older releases of that package
call the same command `huggingface-cli download`, with the same arguments. The
download leaves a `.cache/huggingface/` directory inside each model directory;
that is its own bookkeeping and the scripts ignore it.

Licenses, read on 2026-11-19 and recorded in
`docs/onprem-jarvis/guide-gpu-speech-licenses.md`: Whisper large-v3-turbo is
MIT, `Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice` is Apache-2.0, and the `qwen-tts`
model code that step 2 installed is Apache-2.0. Model cards are edited in
place, so read all three yourself. The weights stay yours; nothing is uploaded
anywhere.

## 4. Prove the install, with no service running

Run each script by hand, exactly as the service runs them: with this
interpreter, from this directory. Then the service has nothing left to prove
but HTTP.

```bash
cd "$VOICE_MODELS"
.venv/bin/python tts_to_opus.py "Testing the local speech install." --output /tmp/t.ogg
ffprobe -v error -show_entries stream=codec_name,sample_rate,channels -of csv=p=0 /tmp/t.ogg
# opus,48000,1

.venv/bin/python transcribe_opus.py /tmp/t.ogg --plain
# a few key=value timing lines, and: Testing the local speech install.

.venv/bin/python combined_vram_benchmark.py --audio /tmp/t.ogg --turns 3
```

The benchmark is the one that answers "will this card hold both models?". It
loads Qwen, then Whisper, alternates three turns, and prints driver-reported
peak memory. The reference 8 GB card peaked at about 6,360 MiB with no
out-of-memory error, eviction or allocator growth. A card that fails here can
still serve, with `SPEECH_ENGINE=cold`: one model per request, loaded and
released, at about 6 s of model load per turn.

The first `tts_to_opus.py` run is slow to start: 18.6 s of wall time for 5.1 s
of generation on the 2026-11-25 run, with transcription 7.9 s and the
benchmark 23 s. The scripts print their own timings (`model_load_seconds`,
`generation_seconds`, `peak_vram_gib`) and the benchmark writes its result to
`artifacts/combined_vram_benchmark.json` as well.

Expect noise around those lines, and ignore all of it:

- the flash-attn warning, expected on a Turing card
- `sox: not found` and the SoX banner under it, harmless because Opus is
  encoded through PyAV
- C compiler warnings about `_POSIX_C_SOURCE` being redefined, on the first
  run only
- notices from `transformers`: a deprecated `return_token_timestamps`,
  generation flags that "may be ignored", and `Setting pad_token_id` once per
  turn

## 5. Hand over to the service

The service finds this install through one setting. Leave it unset if you used
`$HOME/voice_models`; otherwise put the absolute path in the repository's
`.env` on this host:

```bash
SPEECH_VOICE_MODELS_DIR=/absolute/path/to/voice_models
```

**The `.env` reaches the service only through the systemd unit**, which names
it as its `EnvironmentFile`. A foreground run does not read it. So for the
foreground run in the runbook, with an install anywhere but
`$HOME/voice_models`, give the setting on the command line, from the checkout
(the `.venv` here is the repository's, not this install's, and
`deploy/speech/RUNBOOK.md` §2 is what creates it — do that part first):

```bash
cd "$JARVIS_CHECKOUT"
SPEECH_VOICE_MODELS_DIR="$VOICE_MODELS" .venv/bin/python -m onprem_jarvis.speech
```

Without it the foreground service looks in `$HOME/voice_models`, and `/ready`
answers 503 naming the paths it did not find there. For the same reason a `SPEECH_API_TOKEN`
in `.env` is not in force during a foreground run: the log says
`"authenticated":false` and the `curl` lines below work without a header.
Under the unit, with a token set, they need
`-H "Authorization: Bearer <token>"`.

Every other setting has a default, and
`deploy/speech/speech.env.example` explains each one. Then follow
`deploy/speech/RUNBOOK.md` from §2: run it in the foreground once, check
`/ready`, install the user unit.

`/ready` is the install check, asked of the running service, so it answers
only once the foreground run above (or the unit) is up. It names each piece
and whether it is in place, so a 503 points straight at the step above that
did not finish:

```bash
curl -s http://127.0.0.1:8090/ready | python3 -m json.tool
# "ready": true, with interpreter, transcribe_script, tts_script, render_script,
# whisper_model, qwen_model, gpu_device, work_dir and worker all true
```

`worker` is false for the few seconds the resident worker takes to load both
models. The others are false only when a path is missing.

## 6. The GPU lock, and who else may take it

`.gpu.lock` appears in this directory the first time a script runs. The scripts
take it themselves, with `fcntl.flock`, resolved relative to their own
directory. The resident worker holds it for as long as it runs; with
`SPEECH_ENGINE=cold` each request takes it in turn.

On a box where nothing else uses the GPU, this costs you nothing and you can
forget it exists. It earns its place when something else on the host runs these
same scripts from this same directory — another assistant, a bot, a batch
render. Those jobs and this service then queue for the card instead of
colliding on it, and a request's wall time includes any wait.

Two rules follow, and breaking either is hard to diagnose:

- **Never wrap the scripts in your own `flock`** — not in a shell wrapper, a
  systemd `ExecStartPre`, or a sidecar. A `flock` lock belongs to an open file
  description; the script opens the file again and blocks on the lock its own
  parent holds, until its timeout. `docs/design/design-speech-gpu-lock.md`
  has the detail.
- **Run the service as one process.** No `--workers`. GPU admission is
  serialized inside the process, and a second process would admit a second
  job.

To check who holds it: `fuser -v "$VOICE_MODELS/.gpu.lock"`. A script of your
own that hangs and then reports a lock timeout is usually the resident worker
holding it; stop the service, or run it with `SPEECH_ENGINE=cold`.

## Testing a second install beside a working one

A second voice-models directory is the way to try this document on a host that
already has an install. It takes one trap with it. **The lock is per
directory**, so two directories mean two lock files and no protection at all:
the running service's worker and your new one would each load both models, and
on an 8 GB card the second one fails with an out-of-memory error.

So stop the running service for the duration (`systemctl --user stop
onprem-jarvis-speech`), which is a speech outage, and start it again at the
end. Run the new install's service on a port of its own as well, so nothing
reaches the wrong one:

```bash
cd "$JARVIS_CHECKOUT"
SPEECH_VOICE_MODELS_DIR=$HOME/voice_models-test SPEECH_PORT=8091 \
  .venv/bin/python -m onprem_jarvis.speech
```

Three places in this document and the runbook assume the only install, and a
second one must step around each:

- **Do not put the test path in the repository's `.env`** (step 5). The
  working service's unit reads that file, and would come back up on the test
  install.
- **Do not install the user unit** (runbook §2). It would replace the working
  service's unit. The foreground run above is the whole service for a test.
- **Every `curl` goes to port 8091**, not 8090: `/ready` in step 5, and
  `S=http://127.0.0.1:8091` for the runbook's §3 commands.

When the exit test is done, stop the foreground service, check `nvidia-smi`
shows the card free, and start the working one again:
`systemctl --user start onprem-jarvis-speech`. The test directory can then be
deleted.

## Exit test

The install is finished when every line below is true, in order. Each one is a
step above, so the first false line names the step to go back to.

- [ ] `sha256sum -c SHA256SUMS` reports four files `OK` (step 1)
- [ ] `torch.cuda.get_device_name(0)` prints the card (step 2)
- [ ] both `models/` directories exist, with the exact names in step 3
- [ ] `tts_to_opus.py` writes an Ogg that `ffprobe` reports as
      `opus,48000,1`, and it is audible (step 4)
- [ ] `transcribe_opus.py --plain` on that file prints the sentence that was
      synthesized (step 4)
- [ ] `combined_vram_benchmark.py --turns 3` completes with no out-of-memory
      error; record its peak driver-reported MiB (step 4)
- [ ] `curl /ready` answers `"ready": true` with every check true (step 5)
- [ ] `POST /v1/audio/speech` through the service returns a playable Ogg, and
      `POST /v1/audio/transcriptions` on that file returns its text
      (`deploy/speech/RUNBOOK.md` §3 has both commands)

Worth recording on a pass, because they are this card's numbers and not the
reference card's: the benchmark's peak MiB, and the service's measured
transcription and synthesis times against the table in
`deploy/speech/RUNBOOK.md` §3.

**Run from nothing on 2026-11-25**, on an RTX 2060 SUPER (8 GB), as a second
install beside a working one. All eight lines were true, with audibility
judged by the transcription that followed rather than by ear:

| | |
| --- | --- |
| Downloads | Whisper 1.6 GB in 3.5 min, Qwen 2.4 GB in 4.2 min |
| Benchmark peak, driver-reported | 6,360 MiB, flat across all three turns |
| Service start to `/ready` | 8 s |
| Synthesis through the service | 34 characters (2.3 s of audio) in 1.5-1.9 s; 67 (4.1 s) in 2.6 s; 236 (16.0 s) in 10.1 s: 0.63-0.66 s per second of audio |
| Transcription through the service | 0.19-0.48 s; three at once finished at 0.19 / 0.38 / 0.56 s |
| Resident worker's memory | 6,836 MiB in `nvidia-smi` after the 236-character render |

The two shorter files came out the same size to the byte as the October
install's for the same sentences (9,012 and 16,126 bytes); their contents were
not compared.

If a step fails, the runbook's troubleshooting table (§5) is written for the
service. A failure before step 5 is in this document's own steps, and the
message usually names the missing path.

## What this install is not

- **Not a container.** The models need the host's driver, and the install is
  one directory in one account's home. The bridge is the containerized half.
- **Not reachable from another machine** as it stands. The service binds
  loopback. A bridge on a second host goes through `tailscale serve` and a
  shared token: `deploy/speech/RUNBOOK.md` §6, and
  `docs/design/design-two-host-relay.md` for the shape.
- **Not pinned to one card model.** Only the FP32 requirement is: Qwen is
  numerically unstable in FP16 on Turing and BF16 is unsupported there, so the
  scripts run it FP32 with sampling disabled. A newer card inherits that
  setting and loses nothing but a little speed.
