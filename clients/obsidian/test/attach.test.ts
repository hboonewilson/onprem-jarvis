// A note or folder from the vault, put in the next turn's tray.
import assert from "node:assert/strict";
import { test } from "node:test";

import { attachFields, attachment, fileName, noteOffer, noteRoute } from "../src/attach.ts";

const ROOT = "/data/vault";

test("a note becomes the path the agent reads", () => {
  assert.deepEqual(attachment(ROOT, { path: "Projects/Jarvis.md", folder: false }), {
    path: "/data/vault/Projects/Jarvis.md",
  });
});

test("a folder keeps its trailing slash", () => {
  assert.deepEqual(attachment(ROOT, { path: "Projects", folder: true }), { path: "/data/vault/Projects/" });
});

test("without a vault on the bridge, it says how to set one", () => {
  const result = attachment(null, { path: "Projects/Jarvis.md", folder: false });

  assert.ok("problem" in result && result.problem.includes("BRIDGE_VAULT_ROOT"));
});

// As the web page's chips (web/context_view.js, pathLabel): a vault path is too long for a phone.
const names = [
  { description: "a note by its name", path: "/data/vault/Projects/Jarvis.md", name: "Jarvis.md" },
  { description: "a folder by its name, with its slash", path: "/data/vault/Projects/", name: "Projects/" },
  { description: "a file outside the vault the same way", path: "/data/repos/onprem-jarvis/README.md", name: "README.md" },
  // Seen on the iPhone with 0.0.12: a long name pushed the chip's remove button off the screen.
  {
    description: "a long note by how it starts and ends",
    path: "/data/vault/yt/andrej_karpathys_keynote_winner_pitches_at_uc_berkeley_ai_hackathon_2024_awards_ceremony.md",
    name: "andrej_karpathys_ke…_ceremony.md",
  },
  {
    description: "a long folder the same way, with its slash",
    path: "/data/vault/workspaces/a_very_long_folder_name_for_youtube_summaries/",
    name: "a_very_long_folder_…be_summaries/",
  },
];

for (const c of names) {
  test(`a chip names ${c.description}`, () => {
    assert.equal(fileName(c.path), c.name);
  });
}

// The open note, offered above the tray (slice 5).
const NOTE = { path: "Projects/Jarvis.md", folder: false };
const connected = { ready: true, vaultRoot: ROOT, trayFiles: [] as string[] };

test("the open note is offered by name", () => {
  assert.deepEqual(noteOffer(connected, NOTE), { label: "Add Jarvis.md", path: "/data/vault/Projects/Jarvis.md" });
});

const noOffer = [
  { description: "with no note open", state: connected, open: null },
  { description: "before the panel connects", state: { ...connected, ready: false }, open: NOTE },
  { description: "without a vault on the bridge", state: { ...connected, vaultRoot: null }, open: NOTE },
  { description: "once it is in the tray", state: { ...connected, trayFiles: ["/data/vault/Projects/Jarvis.md"] }, open: NOTE },
  {
    description: "when the tray is full",
    state: { ...connected, trayFiles: Array.from({ length: 20 }, (_, i) => `/data/vault/${i}.md`) },
    open: NOTE,
  },
];

for (const c of noOffer) {
  test(`nothing is offered ${c.description}`, () => {
    assert.equal(noteOffer(c.state, c.open), null);
  });
}

// How a vault note travels: as a path the agent reads live, or as a copy.
const CAPABLE = { skills: true, files: true, attachments: true } as const;
const base = {
  ready: true,
  vaultRoot: ROOT,
  trayFiles: [] as string[],
  attachments: [] as { ref: string }[],
  capabilities: CAPABLE,
};
const note = { path: "Projects/Jarvis.md", folder: false };

test("with a vault on the bridge, a note travels as a path", () => {
  // The agent then reads the live file and can write back to it, which is
  // most of why "chat about this" is useful.
  assert.deepEqual(noteRoute(base, note), { kind: "path", path: "/data/vault/Projects/Jarvis.md" });
});

test("without a vault on the bridge, a note travels as a copy", () => {
  // What makes the plug-in work against a bridge on another machine, which
  // it could not do at all before: the agent gets a snapshot it cannot edit.
  assert.deepEqual(noteRoute({ ...base, vaultRoot: null }, note), { kind: "upload" });
});

test("without a vault and without a store, there is nowhere for a note to go", () => {
  const route = noteRoute(
    { ...base, vaultRoot: null, capabilities: { skills: true, files: true, attachments: false } },
    note,
  );

  assert.ok("problem" in route);
});

test("a folder is never a copy: there is no such thing as uploading one", () => {
  const route = noteRoute({ ...base, vaultRoot: null }, { path: "Projects", folder: true });

  assert.ok("problem" in route && route.problem.includes("folder"));
});

test("a note already in the tray by path is not added twice", () => {
  const already = { ...base, trayFiles: ["/data/vault/Projects/Jarvis.md"] };

  assert.deepEqual(noteRoute(already, note), { kind: "already" });
});

// What a note's journey looks like in the bridge log. `web/core` logs
// `web.ui.note.toggled` with the tray's size: it cannot see which route the
// note took, where the user came from, or that it was refused.
test("a note sent as a path logs the route it took", () => {
  assert.deepEqual(attachFields("command", noteRoute(base, note)), {
    action: "command",
    mode: "path",
    outcome: "ok",
  });
});

test("a note sent as a copy logs that instead", () => {
  assert.deepEqual(attachFields("menu", noteRoute({ ...base, vaultRoot: null }, note)), {
    action: "menu",
    mode: "upload",
    outcome: "ok",
  });
});

test("a note already in the tray is logged as such", () => {
  const already = { ...base, trayFiles: ["/data/vault/Projects/Jarvis.md"] };

  assert.deepEqual(attachFields("offer", noteRoute(already, note)), {
    action: "offer",
    mode: "path",
    outcome: "already",
  });
});

test("a refused note logs that it was refused, never why", () => {
  const route = noteRoute({ ...base, vaultRoot: null }, { path: "Projects", folder: true });

  assert.deepEqual(attachFields("share", route), { action: "share", mode: "none", outcome: "refused" });
});

test("a note offered before the panel connected is logged apart from a refusal", () => {
  assert.deepEqual(attachFields("quote", null), { action: "quote", mode: "none", outcome: "not_ready" });
});

test("a note's path never reaches the log", () => {
  const fields: Record<string, string> = attachFields("command", noteRoute(base, note));

  assert.equal(Object.values(fields).join(" ").includes("Jarvis"), false);
});
