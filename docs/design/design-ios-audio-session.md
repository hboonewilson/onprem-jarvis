# The iOS audio session, and why Jarvis lost the microphone

A seven minute read. It explains the fault of 2026-11-25 to 2026-11-30, where
every voice turn in the Obsidian plug-in transcribed as "Thank you."

It also defines four words that the code uses and never explains: **playback**,
**capture**, **session**, and **unlock**.

---

## 1. Sound has two directions

A phone does two different things with sound. Jarvis needs both.

```mermaid
flowchart LR
  you([You]) -->|your voice| mic[Microphone]
  mic -->|CAPTURE| jarvis[Jarvis]
  jarvis -->|PLAYBACK| speaker[Speaker]
  speaker -->|Jarvis's reply| you
```

- **Capture** is sound that comes **in**, from the microphone. The code calls
  this recording.
- **Playback** is sound that goes **out**, to the speaker. This is Jarvis's
  spoken reply.

Remember that these are two separate things. The fault was that one of them
stopped the other.

---

## 2. The audio session is one switch

An iPhone gives each application **one** audio session. Apple's name for it is
`AVAudioSession`. It holds one setting, called a category.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> playback
  playback: playback — sound goes OUT only
  record: record — sound comes IN only
  playAndRecord: playAndRecord — both directions
  playback --> record: the app changes it
  record --> playback: the app changes it
  record --> playAndRecord
  playback --> playAndRecord
```

The important part is the word **one**.

> An application has one audio session. Not one for each page. Not one for each
> sound. One.

If the session is set to `playback`, capture gets no input. The microphone still
appears to work. The track is **live**. The track is **not muted**. It simply
carries no sound.

That last sentence is why this fault was hard. Nothing failed. Nothing threw an
error. We had to measure the silence to see it.

---

## 3. What "unlock" means

**This word is ours, not Apple's.** There is no lock in iOS. There is a rule in
every web browser:

> A web page may not play sound unless a user touch started it.

The rule exists to stop advertisements that make noise. Apple applies it
strictly.

This rule is a problem for Jarvis, because of **time**:

```mermaid
sequenceDiagram
  autonumber
  participant You
  participant Jarvis
  participant Browser
  You->>Jarvis: touch the button
  Note over Browser: the touch is over
  You->>Jarvis: speak, 4 s
  Jarvis->>Jarvis: transcribe, think, make the voice, 15 s
  Jarvis->>Browser: play the reply
  Browser-->>Jarvis: refused, no touch started this
```

The reply arrives about 15 seconds after the touch. By then the browser sees no
touch, and refuses.

So Jarvis does this. **During** the touch, it plays an audio file that holds 50
milliseconds of silence. You hear nothing. But the browser now accepts that this
one audio element is permitted to play. Every later sound from that element
plays without a touch.

The method is named `unlock()` in `web/core/player.js`. "Unlocked" means:

> This audio element is now permitted to play sound.

The silence is **playback**. That matters for the next section.

---

## 4. The fault

`unlock()` is correct and necessary. The error was **when** we called it.

`web/core/controller.js` called it on every touch — including the touch that
starts the recording.

```mermaid
sequenceDiagram
  autonumber
  participant You
  participant Code as Jarvis code
  participant iOS as iOS audio session
  participant Mic as Microphone
  participant Rec as Recorder

  You->>Code: touch "talk"
  Code->>iOS: play 50 ms of silence (unlock)
  Note over iOS: session set to PLAYBACK
  Code->>Mic: give me the microphone
  Mic-->>Code: here is a track<br/>live, not muted
  Note over Mic: but the session<br/>sends sound OUT,<br/>so nothing comes IN
  You->>Mic: "testing testing one two three"
  Mic-->>Rec: silence
  Rec-->>Code: 0 bytes
  Code->>Code: send 0 bytes to Whisper
  Note over Code: Whisper hears nothing<br/>and guesses "Thank you."
```

Two lines, in the wrong order. That is the whole fault.

### What the log showed

```
02:16:11.325  bridge.client.player.unlock.failed   AbortError
02:16:11.681  bridge.client.app.turn.started
02:16:11.687  bridge.client.mic.track.checked      live, muted false
02:16:12.602  bridge.client.player.unlock.failed   AbortError   <- during capture
02:16:15.554  bridge.client.app.recording.stop_tapped
02:16:15.573  bridge.client.mic.recording.stopped  bytes 0, peak 0, rms 0
```

Read line 2 and line 4. Playback started **before** the recording, and again
**inside** it.

Those are the names in the **bridge's** log: the client sends
`web.player.unlock.failed` and the bridge logs it as
`bridge.client.player.unlock.failed`, stamped with which client sent it
(`docs/design/design-client-protocol.md`). Grep the bridge's log for the
`bridge.client.` form.

`peak` and `rms` are the loudness of the stream itself, measured by
`web/core/level.js`. Both are 0. The stream carried nothing, by two separate
measurements.

---

## 5. Why Safari always worked

The same code runs in both places. Only the owner of the session differs.

```mermaid
flowchart TB
  subgraph safari["Safari — worked"]
    s1[Jarvis page] --> s2[WebKit]
    s2 --> s3[audio session]
    s4(("WebKit owns it.<br/>WebKit knows the page<br/>wants both directions,<br/>so it manages them."))
    s2 -.- s4
  end
  subgraph obs["Obsidian plug-in — failed"]
    o1[Jarvis plug-in] --> o2[WKWebView]
    o2 --> o3[Obsidian the app]
    o3 --> o4[audio session]
    o5(("Obsidian owns it.<br/>It does not know what<br/>the plug-in wants, and<br/>it uses the session too."))
    o3 -.- o5
  end
```

A **web view** is a component that shows a web page inside an application.
Apple's is `WKWebView`. The Obsidian plug-in runs in one. Safari is not a web
view; Safari is the browser.

In Safari, WebKit owns the session and manages both directions for the page.

In a web view, the **application** owns the session. Obsidian owns it, and
whatever Obsidian does with it, the plug-in inherits.

### Why it began when it did is still not known

The first explanation offered here was that **Obsidian Mobile 1.15.0**, dated
2026-10-22, added voice recording to Quick Capture and started using the
session. That explanation is **wrong**, and the telemetry built after the fix
is what disproved it.

The first turn to carry client identity, on 2026-12-01, reported
`client_os: ios/18`. Obsidian's own changelog says the Quick Capture voice
feature **requires iOS 26**. So that feature was never available on this
phone, and it cannot be what took the session.

What is proven is the mechanism: playback during capture empties the track,
and moving the playback fixed it. What is **not** proven is why the same code
worked before about 2026-11-25. The honest answer is that we do not know. It
could be a change in Obsidian's session handling for every iOS version, or a
WebKit change in an iOS 18 point release. No measurement from before the fault
exists, because the bridge's log was destroyed by a rebuild
(`deploy/logging/RUNBOOK.md`), which is a second reason that log is now
durable.

**The lesson repeats.** A plausible date is not a cause. The first version of
this section matched a symptom to a changelog and called it an explanation,
which is the same mistake as the camera-bundle theory in section 8.

---

## 6. The repair

Call `unlock()` on the touch that **sends**, not the touch that starts the
recording.

```mermaid
sequenceDiagram
  autonumber
  participant You
  participant Code as Jarvis code
  participant iOS as iOS audio session
  participant Mic as Microphone
  participant Rec as Recorder

  You->>Code: touch "talk"
  Code->>Mic: give me the microphone
  Note over iOS: session stays free<br/>for RECORD
  You->>Mic: "testing testing one two three"
  Mic-->>Rec: your voice
  You->>Code: touch "send"
  Code->>iOS: play 50 ms of silence (unlock)
  Note over iOS: now PLAYBACK,<br/>the recording is over
  Rec-->>Code: 62,337 bytes
  Code->>Code: send to Whisper
  Note over Code: 34 characters,<br/>the real words
```

The send touch is still a user touch, so the browser still permits playback. It
still happens before the reply, which is 15 seconds later. Nothing is lost, and
the microphone keeps the session for the whole recording.

Shipped as plug-in **0.0.20**, commit `d40c7eb`.

A second, smaller fault went with it. Two code paths each called `unlock()` on
one touch. The second `play()` stopped the first, which is the `AbortError`
above.

---

## 7. Proof

One voice turn, 2026-11-30 at 17:04, same phone, same plug-in.

| Field | Before | After |
| --- | --- | --- |
| chunks | 1 | 12 |
| bytes | 0 | 62,337 |
| peak | 0 | 746 |
| rms | 0 | 163 |
| transcript | 10 characters | 34 characters |
| `unlock.failed` | 2 each turn | none |

62,337 bytes in 2.741 s is 22.7 KB/s. Safari gives 23.6 KB/s. The two clients
now agree.

---

## 8. What to keep from this

**Four theories came before the right one.** Three of them blamed the host:

| Theory | Removed by |
| --- | --- |
| A narrow Bluetooth codec | The rate fell to 0.36 KB/s. No codec is that small. |
| The plug-in's own mute | The user toggled it. `app_muted` was false. |
| An iOS permission | The user looked. It was on. |
| A missing key in Obsidian's app | That fails loudly. Obsidian's own recorder works. |

The fourth was the worst, because it named a cause that could not be tested. It
came from a forum report about a **camera** on a different device. A matching
symptom is not a cause.

**What found the fault was one log line with eight fields:**

```
chunks, bytes, mime, ms, muted, app_muted, peak, rms
```

Four of those were added during this investigation. Each theory above died
against one of them.

> Measure the thing. Do not match the symptom.

---

## 9. Questions a reader asks

These came up when this document was first read. Each one is a reasonable
reading of section 3, so the answers belong here.

### Did the 50 ms of silence get mixed into the recording?

No. The silence did not cover your voice, and it was not recorded instead of it.

**Your voice never arrived.** The silence set the audio session to the output
direction. The input direction then held nothing. The microphone gave us a
track that was empty from the first millisecond.

| A reasonable guess | What happened |
| --- | --- |
| 50 ms of silence covered 4 s of speech | The recorder received 4 s of nothing |
| The voice was replaced | The voice was never captured |

This is also why the byte count is **0** and not a small number. There was no
audio to encode.

### One action, two separate effects

This is the part that is easy to merge. When the code plays the 50 ms of
silence, **two different systems react.**

| | System | What it does | How long it lasts |
| --- | --- | --- | --- |
| **A** | The browser | Grants permission: this audio element may send sound out later, with no touch | Until the page closes |
| **B** | iOS | Sets the audio session to the output direction | Until something changes it |

**A is the purpose. B is the side effect that took the microphone.**

We cannot have A without B. Playing sound is the only way to earn the
permission, and playing sound always sets the direction.

So B cannot be avoided. Only its **time** can be chosen. We now pay for it
after the recording.

```mermaid
flowchart TB
  play["play 50 ms of silence"]
  play --> a["A: the browser grants permission<br/>the reply may play later<br/>with no touch"]
  play --> b["B: iOS sets the session<br/>to the output direction"]
  a --> want["What we want"]
  b --> cost["The cost.<br/>Pay it after the recording,<br/>never before."]
```

### Does the send tap play anything?

Yes. It plays the 50 ms of silence. That play is real, and it is what earns the
permission. You cannot hear it.

### Does the send tap let sound come in?

No. It is the **output** direction only. Nothing comes in after the send tap.
Your voice is already captured and sent.

### One correct sentence for the send tap

> The send tap plays 50 ms of silence. That play earns permission for Jarvis's
> reply to go out later, without a touch. It also hands the audio session to the
> output direction, which is now safe, because the recording is over.

### One turn, in order

1. **Talk tap.** Ask for the microphone. Play nothing. The session stays on
   input.
2. **You speak.** 2.7 s, 62,337 bytes. The input direction holds for the whole
   recording.
3. **Send tap.** Play 50 ms of silence. Permission granted. The session moves to
   output.
4. **About 15 seconds pass.** Whisper, then the agent, then the voice.
5. **The reply plays.** No touch is happening, and none is needed. Step 3 paid
   for it.

Input first. Output second. Never both.

---

## Related

- `web/core/player.js` — `unlock`, and the 50 ms of silence
- `web/core/controller.js` — where the call now lives, with the reason
- `web/core/level.js` — `peak` and `rms`, and why a zero needs care here
- `docs/plans/completed/plan-audio-session-contention.md` — the plan and result
- `deploy/tracing/RUNBOOK.md` — why traces could not have found this
