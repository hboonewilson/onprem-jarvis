# Local Voice Models Reference

This directory is a portable reference bundle for the local speech pipeline used on the GPU host. It contains the production speech-to-text and text-to-speech wrappers, the shared long-form renderer, and the benchmark that proves both models can coexist in one CUDA process.

The model checkpoints and Python virtual environment are intentionally not included. They are several gigabytes and are machine-specific. The scripts expect those assets beside them in the directory layout described below.

## Included files

### transcribe_opus.py

Cold-start speech-to-text wrapper using OpenAI Whisper large-v3-turbo.

Responsibilities:

- Accept an audio-file path.
- Decode Ogg/Opus or another PyAV-supported input.
- Resample to mono 16 kHz float32 audio.
- Wait for the shared cross-process GPU lock.
- Load Whisper in FP16 on CUDA device zero.
- Transcribe in the requested language.
- Print either a human-readable benchmark or transcript-only stdout with `--plain`.
- Exit after the request, releasing model memory and the GPU lock.

Example:

    .venv/bin/python transcribe_opus.py input.ogg --plain

The `--plain` contract is useful for OpenClaw. The transcript goes to stdout while timing and VRAM diagnostics go to stderr.

### tts_to_opus.py

Cold-start text-to-speech wrapper using Qwen3-TTS 12Hz 0.6B CustomVoice.

Responsibilities:

- Accept text and an output path.
- Wait for the shared cross-process GPU lock.
- Load Qwen in FP32 on CUDA device zero.
- Generate deterministic speech with a built-in speaker.
- Write a temporary WAV file.
- Encode the result as mono 48 kHz, 32 kbps Ogg/Opus.
- Atomically replace the requested output file.
- Remove temporary files and exit after the request.

Example:

    .venv/bin/python tts_to_opus.py "Hello from the local GPU." --output output.ogg

The default speaker is Aiden. The default instruction asks for a calm, friendly tone.

FP32 is deliberate. The RTX 2060 SUPER is a Turing GPU without BF16 support, and the Qwen sampling path produced invalid probabilities and a CUDA assertion in FP16. Deterministic greedy generation with `do_sample=False` and `subtalker_dosample=False` proved stable.

### combined_vram_benchmark.py

Experimental benchmark for loading Whisper and Qwen in one Python process and keeping both resident on the GPU.

It loads Qwen first, then Whisper, performs alternating Whisper and Qwen inference turns, and records:

- PyTorch allocated and reserved VRAM.
- Peak allocated and reserved VRAM.
- NVIDIA driver-reported memory use.
- Transcripts and generated-audio durations.
- Timing labels for each stage.

Example:

    .venv/bin/python combined_vram_benchmark.py --audio artifacts/qwen3_tts_test.ogg --turns 3

The proven RTX 2060 SUPER result was approximately 6,360 MiB driver-reported peak use on an 8 GB card, leaving roughly 1.4 GiB free. Three alternating turns completed without an out-of-memory error, eviction, CPU fallback, or continued allocator growth.

This proves warm co-residency is feasible. It does not make it the current production architecture. The production wrappers currently cold-start one model per process and exit after each task.

### render_longform_opus.py

Resumable long-form TTS renderer built on the Qwen wrapper.

It imports these shared elements from `tts_to_opus.py`:

- `MODEL`
- `gpu_lock`
- `wav_to_opus`

The renderer splits a document into bounded chunks and smaller synthesis units, caches each completed chunk as a NumPy file, inserts pauses, concatenates the result, and writes one Ogg/Opus narration.

Example:

    .venv/bin/python render_longform_opus.py script.md --output narration.ogg

Short sentence-level synthesis units and dynamic output-token ceilings are important. Larger chunks previously entered repetitive or effectively unbounded generation. Cached parts allow an interrupted render to resume without regenerating completed work.

## Cross-process GPU lock

There is no separate GPU-lock helper module in this bundle.

Both production wrappers define a `gpu_lock()` context manager using Linux `fcntl.flock()`. They coordinate through the same file:

    .gpu.lock

The lock behavior is:

1. Create the lock file if it does not exist.
2. Open it for the duration of the operation.
3. Attempt a nonblocking exclusive advisory lock.
4. Retry every 100 milliseconds while another process owns the lock.
5. Raise a timeout if the wait exceeds the configured limit.
6. Release the lock in a `finally` block.

Because both scripts resolve the lock relative to their own directory, copies intended to coordinate must run from the same reference or deployment directory. Separate directories would create separate lock files and would not serialize GPU work.

The long-form renderer reuses `gpu_lock()` from `tts_to_opus.py` and increases the wait timeout to ten minutes.

The combined benchmark intentionally does not acquire the file lock. It is a controlled single-process experiment that directly owns both loaded models. Do not run it concurrently with production speech jobs unless an external coordinator protects the GPU.

## Warm versus cold model lifecycle

The bundle demonstrates two distinct architectures.

### Current production pattern: cold start

`transcribe_opus.py` and `tts_to_opus.py` each:

- start a new process;
- acquire the shared GPU lock;
- load one model;
- perform one task;
- exit and return GPU memory to the system.

Advantages:

- Simple failure isolation.
- GPU remains free between requests.
- No long-running worker lifecycle to supervise.
- Model processes naturally reset after each job.

Tradeoffs:

- Every request pays model-loading latency.
- STT and TTS cannot overlap because of the shared lock.

### Proven experimental pattern: warm co-residency

`combined_vram_benchmark.py` loads both models once and alternates inference in a single process.

Advantages:

- Removes repeated model-loading latency.
- Enables a future low-latency resident voice worker.

Tradeoffs:

- Leaves only about 1.4 GiB of VRAM headroom on this GPU.
- Requires serialized inference and bounded generation.
- Needs worker supervision, request queuing, cancellation, health checks, and recovery from CUDA faults.
- Competes poorly with unrelated GPU workloads.

The benchmark should inform a future service design, not be treated as the service itself.

## Expected directory layout

To execute the scripts directly from this reference directory, arrange the assets like this:

    reference/voice_models/
      .venv/
      .gpu.lock
      models/
        whisper-large-v3-turbo/
        Qwen3-TTS-12Hz-0.6B-CustomVoice/
      artifacts/
      transcribe_opus.py
      tts_to_opus.py
      combined_vram_benchmark.py
      render_longform_opus.py

On the GPU host, the operational environment and models live under a
directory of your choosing, by default:

    $HOME/voice_models/

The reference bundle contains scripts and documentation only.

## Runtime dependencies

The captured working environment used Python 3.12 and these key packages:

- torch 2.14.0
- transformers 4.57.3
- accelerate 1.12.0
- safetensors 0.8.0
- av 18.1.0
- numpy 2.5.3
- soundfile 0.14.0
- qwen-tts 0.1.1

Additional system requirements:

- Linux for `fcntl.flock()`.
- A CUDA-capable NVIDIA GPU.
- A compatible NVIDIA driver.
- FFmpeg or an equivalent codec stack with libopus support for surrounding integrations.
- Enough disk space for both model checkpoints and temporary audio.

Package versions are also recorded in `requirements-reference.txt`.

## Model and precision choices

Whisper:

- Checkpoint: OpenAI Whisper large-v3-turbo.
- Precision: FP16.
- Attention: PyTorch scaled dot-product attention.
- Input: decoded and resampled to mono 16 kHz float32.

Qwen TTS:

- Checkpoint: Qwen3-TTS 12Hz 0.6B CustomVoice.
- Precision: FP32 for Turing stability.
- Attention: PyTorch scaled dot-product attention.
- Generation: deterministic greedy mode.
- Output: mono 48 kHz Ogg/Opus at 32 kbps.

The checkpoint directories are local filesystem paths, so the wrappers do not need to download model weights during normal execution.

## Operational cautions

- Do not assume copied scripts share a GPU lock unless they resolve the same `.gpu.lock` path.
- Do not run the co-residency benchmark beside production jobs without external serialization.
- Keep TTS replies bounded. Long generations can repeat or hit output ceilings.
- The current Whisper wrapper is best suited to completed voice notes. Long audio may require timestamp or chunking options in Transformers.
- Validate input existence and CUDA availability before model loading.
- Stage output in an approved media directory when integrating with OpenClaw or Telegram.
- Treat stderr diagnostics separately from transcript-only stdout.
- This bundle contains no model weights, secrets, OpenClaw configuration, Telegram tokens, or user audio.

## Integrity

`SHA256SUMS` records hashes for the four copied Python scripts. Verify them after transport with:

    sha256sum -c SHA256SUMS

