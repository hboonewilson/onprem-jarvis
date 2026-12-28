# Layer 3: splitting replies into smaller speech chunks

Date: 2026-10-18. Branch: `speech-routing-optimization`, merged to main
(`3583af4`). A record of what this layer changed and measured on that day,
not a description of today's service.

**Superseded.** `bounded_units`, the splitter described here, is no longer the
default. The continuity findings of 2026-10-23
([findings](findings-tts-continuity-2026-10-23.md)) found that it cut phrases
mid-thought, and the paired comparison of the same day
([findings](findings-sentence-tts-comparison-2026-10-23.md)) led to sentence
units with whole-reply buffering
([design](design-preservation-and-buffering.md)). `bounded` remains available
for comparison only. Every "now" below means 2026-10-18.

## In short

The speech service now cuts a reply into smaller pieces before turning it into
audio. This means:

- **Speech starts sooner.** A reply that opens with a long sentence now starts
  speaking in about 2.7 s instead of 8.4 s.
- **The long mid-reply silences are gone.** The worst one used to be 5.8 s.
  In testing it is now 0.

The cost is a bit more rendering work, plus more places where the voice pauses
between phrases. A listening check on the phone is not recorded.

Nothing else changed. The model, voice, precision, sampling settings, token
limits and pause lengths are the same as before.

## Terms used here

- **Unit:** a piece of reply text that the speech model renders in one go.
  The phone can't play a unit until it has been rendered completely.
- **First audio:** the time from the speech request to the first unit's audio
  being ready. It doesn't include speech recognition, the agent's thinking
  time or network delay to the phone.
- **Supply gap:** time the player sits waiting because it has already played
  everything it was sent. This is the "awkward pause" problem.
- **Runaway:** one known test text, about a date, where the model doesn't stop
  talking and runs until it hits its token limit.

## The problem

Rendering a whole unit was the bottleneck, and it caused two failures:

1. **Slow start.** If the first sentence is long, nothing plays until all of it
   is rendered.
2. **Pauses mid-reply.** While one unit plays, the next one renders. If the
   next one is long, the player finishes and waits.

The old splitter cut only at clause boundaries such as commas. A long sentence
with no clauses was never cut, however long it took to render.

## The change

The new splitter, `bounded_units`, works like this:

- **First unit:** aims for about 60 characters. A tiny opener such as "Sure."
  is joined to the words that follow it, so the first thing you hear is useful.
- **Later units:** each is sized to finish rendering before the audio already
  queued runs out. The size is estimated from character counts and capped at
  80 characters.
- **Where it cuts:** at a clause boundary if there is one, otherwise between
  words. It never cuts inside a word.
- **What can run long:** a single unbreakable word can go over the target, and
  so can a leftover piece that would otherwise be shorter than 24 characters.
- **Text and pauses:** these are kept exactly as before.

The old splitter, `ramp_units`, is still in the code for rollback.

### One tuning round

The later-unit size comes from how much audio is queued, multiplied by a
ratio:

- **First try, ratio 1.2:** it passed the startup and pause targets. A
  simulated playback still had a 0.93 s silence, though: a 0.44 s wait for audio
  on top of a pause already in the speech.
- **Refined, ratio 1.05:** this makes later units slightly smaller. The
  first-unit target stayed the same. This is the version now running.

Character counts are only a rough guess at how long speech will take; they
don't measure it.

## How it was tested

- **Texts:** seven fixed test texts, each run three times in a row under each
  splitter: the old one, the first try and the refined one. That is 63 calls,
  and all of them succeeded.
- **Clean runs:** they ran against the live speech service with nothing else
  using it. Each call was matched to the service's own logs by request ID.
- **Pauses:** these were measured by simulating playback at 1.25× speed,
  starting the moment each unit arrived. This is a simulation, not
  measurement from a real phone speaker.
- **Targets:** these were set before the runs:

  | Target | Met? |
  | --- | --- |
  | Long-first and opener cases start at least 30% faster | Yes (68%, 65%) |
  | Short replies within 0.2 s of before | Yes |
  | Old large gaps reduced by at least 75% | Yes (to 0) |
  | Remaining ordinary gaps at most 0.5 s | Yes |
  | No new cases hitting the token limit | Yes |

Three runs per case is enough to show a median but not the worst case.

## Results

| Test text | First audio, before → after | Longest gap, before → after |
| --- | --- | --- |
| Short reply | 1.40 → 1.43 s | 0 → 0 s |
| Long first sentence | **8.41 → 2.70 s** | 0 → 0 s |
| Tiny opener, then a long sentence | **8.42 → 2.94 s** | 0 → 0 s |
| Long later sentence, no commas | 2.03 → 2.00 s | **5.80 → 0 s** |
| Long later sentence, with commas | 1.99 → 1.99 s | **1.84 → 0 s** |
| Date (control) | 2.47 → 2.55 s | 0 → 0 s |
| Known runaway | 9.49 → 9.57 s | 0 → 0 s |

The figures are medians of three runs. The very first short reply after a
restart took 1.74 s, so 1.43 s is typical rather than guaranteed.

### What it cost

- **More rendering:** in the changed cases, rendering took 13–20% longer in
  total, because smaller pieces are less efficient.
- **Finished sooner anyway:** the whole reply still finished playing sooner,
  because rendering now overlaps with playback:

  | Test text | Whole reply finished |
  | --- | --- |
  | Long first sentence | 21.19 → 17.25 s |
  | Tiny opener, then a long sentence | 19.31 → 15.80 s |
  | Long later sentence, no commas | 21.10 → 17.93 s |
  | Long later sentence, with commas | 17.81 → 17.92 s (about the same) |

- **More pauses:** the reply has more, shorter pauses. In the no-commas sample,
  six pauses are over 0.35 s, against three before. Only a person listening can
  say whether that sounds natural.

### Silence in the audio itself

The simulated playback files combine any wait for audio with any pause the
voice itself makes. Silence here means quieter than −35 dB for at least
0.35 s.

| Sample | Longest silence |
| --- | --- |
| No commas, before | 6.32 s |
| No commas, first try | 0.93 s |
| No commas, refined | 0.54 s |
| Long first sentence, refined | 0.50 s |
| Tiny opener, refined | 0.49 s |

### Nothing got lost

- **Long cases:** Whisper transcribed all six before-and-after samples and
  recovered every word, with no differences.
- **Unchanged cases:** for the short, date and runaway texts, the audio is
  byte-for-byte identical to before.

Neither check shows whether the phrasing sounds natural where the cut points
moved.

### Interrupting a reply

This was one test in which a new request cut off a reply in progress.

- **Before (layer 2):** the new request waited 8.34 s in the queue, and its
  audio was ready at 9.06 s.
- **Now:** it waited 2.06 s, and its audio was ready at 2.80 s.

The improvement comes from the in-progress unit being smaller. The service
still finishes the unit it is working on before it stops, so cancelling only
happens between units. Evidence:
`runs/layer3-refined-cancel-2026-10-18/verified.json`.

### Still broken

The known runaway hit its token limit in all three runs under every splitter.
Splitting can't fix that, because it is a model problem. No other case hit the
limit.

## Decision

Keep the refined splitter (merged). It speeds up the start, which was the top
priority, and removes the pauses we could reproduce, without holding back
audio at the start. No other model or playback changes are included.

**Next:**

1. Listen on the phone for both the start of a reply and its rhythm.
2. Look into the date runaway.

## Files

Local only, not in git: `runs/layer3-baseline-2026-10-18/`,
`runs/layer3-candidate-2026-10-18/` and `runs/layer3-refined-2026-10-18/`
(saved audio, JSONL records, settings hashes, the analysis scripts and their
results, and before/after listening files under `quality/`). The scripts
expect that run's paths; run them with `PYTHONPATH=src .venv/bin/python`.

## Rerun the tests

```bash
.venv/bin/python scripts/speech-investigate.py --repeat 3 --out runs/new-unit-check
.venv/bin/python scripts/speech-investigate.py --cases uneven_no_clause --repeat 1 \
  --cancel-after-first --out runs/new-cancel-check
```

## Roll back

1. In `src/onprem_jarvis/speech_worker/models.py`, switch the splitter from
   `bounded_units` back to `ramp_units`, and remove or update the diagnostics
   added for the new splitter. A copy of the original file is at
   `runs/layer3-baseline-2026-10-18/baseline-models.py`.
2. Restart `onprem-jarvis-speech`.
3. Run a short live test and check the service reports ready.

## Checks

- **Unit tests:** they cover cutting between words, preferring clause
  boundaries, keeping text and pauses, tiny openers, unbreakable words and the
  slow-continuation case.
- **Worker test:** it checks that the real speech path uses the new splitter
  and keeps the voice and generation settings.
- **Project checks:** format, lint and strict mypy pass, and so do all 1,021
  tests, at 99.34% coverage.
- **Torch suite:** all 33 tests pass.
- **GPU note:** stop the speech service before running the tests, then
  restart it. While running, it holds GPU memory, and a second copy loaded by
  the tests can run out of the 8 GB GPU.

**Not yet done:** a person listening to it, and real phone playback. Automatic
word checks catch missing words, but they can't tell whether the voice sounds
right.
