// What the panel shows, over scripted runs of the core. The snapshots
// (test/snapshots/) are the review: read the diff when one changes, and
// update them with `npm run test:update` only if the new screens are right.
import assert from "node:assert/strict";
import { dirname, join, basename } from "node:path";
import { snapshot, test } from "node:test";

import type { State, TrayUpload } from "jarvis-core";
import { initialState, reduce } from "jarvis-core-state";
import { panel } from "../src/panel.ts";
import { script, server, type Step } from "./screen.ts";

snapshot.setResolveSnapshotPath((file) => join(dirname(file ?? ""), "..", "test", "snapshots", `${basename(file ?? "", ".mjs")}.ts.snap`));
const asText = { serializers: [(value: unknown) => String(value)] };

const VAULT = "/data/vault";
const connect: Step[] = [
  { does: "socket opens", actions: [{ type: "connection.changed", status: "open" }] },
  { does: "bridge says ready, with a vault", actions: [server("hello.ack", { ready: true, vault_root: VAULT })] },
];

/** A text turn `t` answered with `reply`, spoken through, then idle. */
function textTurn(t: string, ask: string, reply: string, heard = true): Step[] {
  return [
    { does: `send "${ask}"`, actions: [{ type: "turn.started", turn: t, mode: "text", text: ask }] },
    { does: "reply streams", actions: [server("reply.delta", { text: reply.slice(0, 8) }, t)] },
    { does: "reply text done", actions: [server("reply.final", { text: reply }, t)] },
    {
      does: heard ? "voice plays" : "voice plays while the app is in the background",
      actions: [server("reply.segment", { segment: 0, text: reply }, t), { type: "playback.changed", speaking: true, turn: t }],
    },
    {
      does: "voice ends, turn idle",
      actions: [{ type: "playback.changed", speaking: false, turn: t }, server("status", { phase: "idle", label: "" }, t)],
    },
  ];
}

/** "Now" for the past-sessions list's day headings (the tests run in UTC). */
const NOW = new Date("2026-10-22T12:00:00Z");
const show = (state: State) => panel(state, NOW);

/** A turn as the bridge's history keeps it. */
const kept = (turn: string, heard: string, reply: string) => ({ turn, at: "2026-10-21T09:30:00Z", heard, context: {}, reply, outcome: "answered" });
const SESSIONS = [
  { key: "s-2", started_at: "2026-10-22T11:00:00Z", last_at: "2026-10-22T11:05:00Z", turns: 1, title: "What's on today?" },
  { key: "s-1", started_at: "2026-10-21T09:00:00Z", last_at: "2026-10-21T09:30:00Z", turns: 2, title: "Plan the trip" },
];

const scenarios: { description: string; steps: Step[] }[] = [
  { description: "connecting to the bridge", steps: [...connect, { does: "connection drops", actions: [{ type: "connection.changed", status: "reconnecting" }] }] },
  { description: "a text turn, heard through", steps: [...connect, ...textTurn("t-1", "What's on today?", "Two meetings and a run.")] },
  {
    description: "two turns, the newest at the top",
    steps: [...connect, ...textTurn("t-1", "First?", "One."), ...textTurn("t-2", "Second?", "Two.").slice(0, 3)],
  },
  {
    description: "a voice turn",
    steps: [
      ...connect,
      { does: "attach a note", actions: [{ type: "tray.file.toggled", path: `${VAULT}/Projects/Jarvis.md` }] },
      { does: "tap Start talking", actions: [{ type: "turn.started", turn: "t-1", mode: "voice", files: [`${VAULT}/Projects/Jarvis.md`] }] },
      { does: "tap Done talking", actions: [{ type: "recording.finished" }] },
      { does: "bridge hears it", actions: [server("transcript", { text: "Remind me at five." }, "t-1")] },
      ...textTurn("t-1", "", "Done, five o'clock.").slice(1),
    ],
  },
  {
    description: "a reply arrives while the app is in the background",
    steps: [
      ...connect,
      { does: "app goes to the background", actions: [{ type: "host.visibility", visible: false }] },
      ...textTurn("t-1", "Summarise my week.", "Mostly the Obsidian plug-in.", false),
      { does: "app comes back", actions: [{ type: "host.visibility", visible: true }] },
    ],
  },
  {
    description: "a note in the tray goes with the next turn",
    steps: [
      ...connect,
      { does: "attach a note", actions: [{ type: "tray.file.toggled", path: `${VAULT}/Projects/Jarvis.md` }] },
      { does: "attach a file outside the vault", actions: [{ type: "tray.file.toggled", path: "/data/repos/README.md" }] },
      { does: "send", actions: [{ type: "turn.started", turn: "t-1", mode: "text", text: "What's in these?", files: [`${VAULT}/Projects/Jarvis.md`, "/data/repos/README.md"] }] },
    ],
  },
  {
    description: "the connection drops mid-turn",
    steps: [
      ...connect,
      { does: 'send "hello"', actions: [{ type: "turn.started", turn: "t-1", mode: "text", text: "hello" }] },
      { does: "connection drops", actions: [{ type: "connection.changed", status: "reconnecting" }] },
    ],
  },
  {
    description: "the device blocks playback until a tap",
    steps: [
      ...connect,
      ...textTurn("t-1", "hi", "Hello.").slice(0, 3),
      { does: "playback refused", actions: [{ type: "error.raised", error: { code: "playback_blocked", message: "Tap Play reply to hear it.", retryable: true } }] },
    ],
  },
];

const SKILLS = [
  { name: "github", description: "Issues and pull requests." },
  { name: "weather", description: "Forecasts." },
];

scenarios.push(
  {
    description: "a skill goes with a voice turn",
    steps: [
      ...connect,
      { does: "bridge lists skills", actions: [server("skills", { skills: SKILLS })] },
      { does: "pick github", actions: [{ type: "tray.toggled", name: "github" }] },
      { does: "attach a note", actions: [{ type: "tray.file.toggled", path: `${VAULT}/Projects/Jarvis.md` }] },
      { does: "tap Start talking", actions: [{ type: "turn.started", turn: "t-1", mode: "voice", skills: ["github"], files: [`${VAULT}/Projects/Jarvis.md`] }] },
      { does: "bridge hears it", actions: [server("transcript", { text: "Any open issues?" }, "t-1")] },
    ],
  },
  {
    description: "the agent uses tools, then speaks sentence by sentence",
    steps: [
      ...connect,
      { does: 'send "Check the build"', actions: [{ type: "turn.started", turn: "t-1", mode: "text", text: "Check the build" }] },
      { does: "agent uses a tool", actions: [server("status", { phase: "agent_running", label: "Using tools…" }, "t-1")] },
      { does: "reply text done", actions: [server("reply.final", { text: "It passed. Two warnings." }, "t-1")] },
      {
        does: "first sentence plays",
        actions: [
          server("reply.segment", { segment: 0, text: "It passed." }, "t-1"),
          server("reply.segment", { segment: 1, text: "Two warnings." }, "t-1"),
          { type: "playback.changed", speaking: true, turn: "t-1" },
          { type: "playback.segment", segment: 0 },
        ],
      },
      { does: "second sentence plays", actions: [{ type: "playback.segment", segment: 1 }] },
    ],
  },
  {
    description: "a turn interrupted mid-reply",
    steps: [
      ...connect,
      ...textTurn("t-1", "Tell me a story", "Once upon a time").slice(0, 2),
      { does: "tap Interrupt", actions: [{ type: "turn.aborted" }] },
    ],
  },
  {
    description: "the mic is muted and the voice off",
    steps: [...connect, { does: "mute the mic", actions: [{ type: "mic.mute.toggled" }] }, { does: "turn the voice off", actions: [{ type: "volume.changed", volume: 0 }] }],
  },
  {
    description: "the mic records nothing",
    steps: [
      ...connect,
      { does: "tap Start talking", actions: [{ type: "turn.started", turn: "t-1", mode: "voice" }] },
      {
        does: "the recording comes back empty",
        actions: [{ type: "turn.aborted" }, { type: "error.raised", error: { code: "mic_stalled", message: "Reload the page and tap again.", retryable: true } }],
      },
    ],
  },
  {
    description: "an out-of-date plug-in is told to update, not to reload",
    steps: [
      ...connect,
      {
        does: "the bridge turns out to speak a newer protocol",
        actions: [
          {
            type: "error.raised",
            error: { code: "version_stale", message: "Update it to carry on.", retryable: false },
          },
        ],
      },
    ],
  },
  {
    description: "a new session clears the conversation",
    steps: [
      ...connect,
      ...textTurn("t-1", "First?", "One."),
      { does: "tap New session", actions: [{ type: "session.ended" }] },
      ...textTurn("t-2", "Fresh start?", "Yes.").slice(0, 3),
    ],
  },
  {
    description: "the transcript comes back from the bridge after a restart",
    steps: [
      ...connect,
      { does: "history arrives", actions: [{ type: "history.current", key: "s-1", turns: [kept("t-1", "Plan the trip", "Sure."), kept("t-2", "And the hotel?", "Booked.")] }] },
    ],
  },
  {
    description: "past sessions: list them, read one, go back",
    steps: [
      ...connect,
      { does: "tap Past sessions", actions: [{ type: "past.opened" }] },
      { does: "the list arrives", actions: [{ type: "past.listed", current: "s-2", sessions: SESSIONS }] },
      { does: "tap yesterday's", actions: [{ type: "past.viewing", key: "s-1" }] },
      { does: "its turns arrive", actions: [{ type: "past.viewed", key: "s-1", turns: [kept("t-1", "Plan the trip", "Sure."), kept("t-2", "And the hotel?", "Booked.")] }] },
      { does: "tap Back", actions: [{ type: "past.opened" }, { type: "past.listed", current: "s-2", sessions: SESSIONS }] },
      { does: "tap Back again", actions: [{ type: "past.closed" }] },
    ],
  },
  {
    description: "past sessions cannot be read",
    steps: [...connect, { does: "tap Past sessions", actions: [{ type: "past.opened" }] }, { does: "the bridge fails", actions: [{ type: "past.failed" }] }],
  },
);

for (const { description, steps } of scenarios) {
  test(`panel: ${description}`, (t) => {
    t.assert.snapshot(script(steps, show), asText);
  });
}

// The bug the phone found in 0.0.2: a missed reply must offer a way to play it.
test("a reply missed in the background is offered to play", () => {
  let state = initialState();
  const steps = [...connect, { does: "", actions: [{ type: "host.visibility", visible: false }] }, ...textTurn("t-1", "a", "b", false)];
  for (const step of steps) for (const action of step.actions) state = reduce(state, action);
  state = reduce(state, { type: "host.visibility", visible: true });

  const shown = panel(state as State);

  assert.equal(shown.card?.button, "Play reply");
  assert.equal(shown.main.disabled, false);
});

// Seen on the iPhone in 0.0.6: the chip left the tray on send and showed nowhere.
test("a note sent with a turn stays on that message", () => {
  let state = reduce(initialState(), { type: "connection.changed", status: "open" });
  state = reduce(state, server("hello.ack", { ready: true, vault_root: VAULT }));
  const files = [`${VAULT}/Projects/Jarvis.md`];
  state = reduce(state, { type: "turn.started", turn: "t-1", mode: "text", text: "What's in it?", files });

  assert.deepEqual(panel(state as State).entries, [
    { role: "user", text: "What's in it?", files: [{ name: "Jarvis.md", path: `${VAULT}/Projects/Jarvis.md` }] },
  ]);
});

// The same defect as above, found again on the iPhone in 0.0.15: an upload
// left the tray on send and showed nowhere, so nothing said what was sent.
test("a file attached to a turn stays on that message", () => {
  let state = reduce(initialState(), { type: "connection.changed", status: "open" });
  state = reduce(state, server("hello.ack", { ready: true, capabilities: { skills: true, files: true, attachments: true } }));
  state = reduce(state, { type: "attachment.offered", ref: "r1", name: "Post_chiefs_run.gpx", bytes: 9 });
  state = reduce(state, server("attachment.accepted", { ref: "r1", id: "abc123XYZ", chunk_bytes: 262144 }));
  state = reduce(state, server("attachment.stored", { id: "abc123XYZ", name: "Post_chiefs_run.gpx", bytes: 9 }));
  state = reduce(state, { type: "turn.started", turn: "t-1", mode: "text", text: "What is this?", attachments: ["abc123XYZ"] });

  assert.deepEqual(panel(state as State).entries, [
    { role: "user", text: "What is this?", attachments: [{ name: "Post_chiefs_run.gpx" }] },
  ]);
});

test("a voice turn's notes stay on what was heard", () => {
  let state = reduce(initialState(), { type: "connection.changed", status: "open" });
  state = reduce(state, server("hello.ack", { ready: true, vault_root: VAULT }));
  state = reduce(state, { type: "turn.started", turn: "t-1", mode: "voice", files: [`${VAULT}/a.md`] });
  state = reduce(state, server("transcript", { text: "Read this." }, "t-1"));

  assert.deepEqual(panel(state as State).entries[0].files?.map((f) => f.name), ["a.md"]);
});

// The tray empties as the mic opens; until the question shows, the tray shows what went with it.
test("a voice turn's notes stay in the tray while you talk", () => {
  let state = reduce(initialState(), { type: "connection.changed", status: "open" });
  state = reduce(state, server("hello.ack", { ready: true, vault_root: VAULT }));
  state = reduce(state, { type: "turn.started", turn: "t-1", mode: "voice", files: [`${VAULT}/a.md`] });

  const shown = panel(state as State);
  assert.deepEqual(shown.chips.map((c) => c.name), ["a.md"]);
  assert.equal(shown.trayLocked, true);
});

test("once the question shows, its notes are on it and the tray is free", () => {
  let state = reduce(initialState(), { type: "connection.changed", status: "open" });
  state = reduce(state, { type: "turn.started", turn: "t-1", mode: "voice", files: [`${VAULT}/a.md`] });
  state = reduce(state, server("transcript", { text: "Read this." }, "t-1"));

  const shown = panel(state as State);
  assert.deepEqual(shown.chips, []);
  assert.equal(shown.trayLocked, false);
});

// The text box is at the top, so the newest turn is next to it.
test("the newest turn comes first, each question above its reply", () => {
  let state = reduce(initialState(), { type: "connection.changed", status: "open" });
  for (const t of ["t-1", "t-2"]) {
    state = reduce(state, { type: "turn.started", turn: t, mode: "text", text: `ask ${t}` });
    state = reduce(state, server("reply.final", { text: `reply ${t}` }, t));
    state = reduce(state, server("status", { phase: "idle", label: "" }, t));
  }

  assert.deepEqual(
    panel(state as State).entries.map((e) => e.text),
    ["ask t-2", "reply t-2", "ask t-1", "reply t-1"],
  );
});

// Slice 2: the panel is the conversation, not a glimpse of it.
test("the whole conversation is shown", () => {
  let state = reduce(initialState(), { type: "connection.changed", status: "open" });
  for (let i = 0; i < 10; i++) state = reduce(state, { type: "turn.started", turn: `t-${i}`, mode: "text", text: `ask ${i}` });

  assert.equal(panel(state as State).entries.length, 10);
});

test("a new session needs the bridge", () => {
  const offline = reduce(initialState(), { type: "connection.changed", status: "open" });
  const ready = reduce(offline, server("hello.ack", { ready: true }));

  assert.deepEqual([panel(offline as State).header.newDisabled, panel(ready as State).header.newDisabled], [true, false]);
});

// Uploads in the tray: a copy on the bridge, as against a referenced note.
/** The core's state with `over` merged in, for the pure panel. */
const state = (over: Partial<State> = {}): State => ({ ...initialState(), ...over }) as State;

const upload = (over: Partial<TrayUpload> = {}): TrayUpload => ({
  ref: "r1",
  id: "abc123XYZ",
  name: "notes.md",
  bytes: 100,
  status: "stored",
  sent: 100,
  ...over,
});

test("an upload is its own kind of chip", () => {
  const shown = panel(state({ attachments: [upload()] }));

  assert.deepEqual(shown.chips, [
    { kind: "upload", name: "notes.md", key: "r1", status: "stored", percent: 100 },
  ]);
});

test("an upload still going shows how far it has got", () => {
  const shown = panel(state({ attachments: [upload({ status: "sending", sent: 25 })] }));

  assert.equal(shown.chips[0].percent, 25);
});

test("an upload that failed says why on the chip", () => {
  const failed = upload({ status: "failed", problem: "That file is too large." });

  assert.equal(panel(state({ attachments: [failed] })).chips[0].status, "failed");
});

test("uploads come after the skills and the notes", () => {
  const shown = panel(
    state({ tray: ["weather"], trayFiles: ["/data/vault/a.md"], attachments: [upload()] }),
  );

  assert.deepEqual(
    shown.chips.map((chip) => chip.kind),
    ["skill", "file", "upload"],
  );
});

test("the paperclip shows only where the bridge takes attachments", () => {
  assert.equal(panel(state()).attach, false);
  assert.equal(
    panel(state({ capabilities: { skills: true, files: true, attachments: true } })).attach,
    true,
  );
});
