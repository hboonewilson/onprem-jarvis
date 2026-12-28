// Every host event, against the rules that decide what reaches the bridge.
//
// `web/core/diagnostics.js` keeps only the field names in `SHIPPED_FIELDS`
// and only names matching its `EVENT` pattern — and it drops the rest in
// silence. A host event with a misspelt field looks fine on the console and
// arrives at the bridge empty, which is how `web.mic.muted` stayed invisible
// for a whole debugging session (docs/plans/active/plan-client-diagnostics.md).
//
// This list must hold every `web.host.*` event the shell logs, and invent
// none. Nothing in THIS file checks that: the claim used to be "if one moves
// without the other, this fails", which described a check that did not exist
// and was true only by luck. The real gate is
// `tests/unit/test_doc_events.py`, which compares this list, the code and the
// README table in all three directions.
import assert from "node:assert/strict";
import { test } from "node:test";
import { SHIPPED_FIELDS, toClientLog } from "jarvis-diagnostics";

/** One event as the plug-in logs it, with a field value of the right kind. */
const EVENTS: { event: string; level: "info" | "warn"; fields: Record<string, string | number | boolean> }[] = [
  { event: "web.host.plugin.loaded", level: "info", fields: { ms: 18 } },
  { event: "web.host.plugin.unloaded", level: "info", fields: { open: 1 } },
  { event: "web.host.panel.opened", level: "info", fields: { mode: "sidebar" } },
  { event: "web.host.panel.closed", level: "info", fields: { ms: 94_000 } },
  { event: "web.host.device.probed", level: "info", fields: { mime: "audio/mp4", state: "maybe", outcome: "ok" } },
  { event: "web.host.command.invoked", level: "info", fields: { action: "chat-about-selection" } },
  { event: "web.host.ribbon.tapped", level: "info", fields: {} },
  { event: "web.host.menu.invoked", level: "info", fields: { action: "attach-note", mode: "file" } },
  { event: "web.host.note.attached", level: "info", fields: { action: "menu", mode: "path", outcome: "ok" } },
  { event: "web.host.quote.added", level: "info", fields: { chars: 412 } },
  { event: "web.host.quote.cleared", level: "info", fields: { action: "sent" } },
  { event: "web.host.paste.received", level: "info", fields: { files: 1, bytes: 82_114, mime: "image/jpeg" } },
  { event: "web.host.drop.received", level: "info", fields: { files: 2, bytes: 4_096, mime: "unknown" } },
  { event: "web.host.keyboard.shown", level: "info", fields: {} },
  { event: "web.host.keyboard.hidden", level: "info", fields: {} },
  { event: "web.host.audio.restarted", level: "info", fields: { code: "mic_stalled", files: 1, skills: 0 } },
  {
    event: "web.host.request.failed",
    level: "warn",
    fields: { outcome: "threw", code: 0, ms: 2_014, error: "TypeError" },
  },
  { event: "web.host.storage.failed", level: "warn", fields: { action: "write", error: "SecurityError" } },
  { event: "web.host.log.dropped", level: "warn", fields: { chunks: 3 } },
];

for (const { event, level, fields } of EVENTS) {
  test(`${event} reaches the bridge whole`, () => {
    const frame = toClientLog(level, event, fields);

    assert.notEqual(frame, null, "the name does not match the EVENT pattern");
    assert.equal(frame?.payload.event, event.slice("web.".length));
    assert.deepEqual(frame?.payload.fields, fields, "a field name outside SHIPPED_FIELDS was dropped");
  });
}

test("every field a host event uses is one the bridge keeps", () => {
  const used = [...new Set(EVENTS.flatMap(({ fields }) => Object.keys(fields)))].sort();

  assert.deepEqual(
    used.filter((field) => !SHIPPED_FIELDS.has(field)),
    [],
  );
});
