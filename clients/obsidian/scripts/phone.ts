/**
 * The phone check: the few things only a real iPhone can test, each proved by
 * an event in the bridge's log, so nobody has to report back what happened.
 * The user does the steps; `npm run phone` reads the log and says which passed.
 *
 * Everything else is tested on the development host: `npm test` (state and panel) and
 * `npm run e2e` (real Obsidian). Add a check here only for what those cannot
 * reach: iOS audio and mic rules, and the app going to the background.
 *
 * A step belongs here only if its proof is **unique to it**. The iOS share
 * sheet was a step until 2026-11-16 and is not one now: its proof,
 * `bridge.attachment.stored`, is written by any attachment, so step 8's photo
 * passed it and the check reported a route nobody had run. Verifying it needs
 * an event of the plug-in's own, which is parked in
 * `docs/plans/parked/plan-ios-share-sheet-check.md`.
 */

/** One JSON line of the bridge's log. */
export interface LogEvent {
  ts: string;
  level: string;
  event: string;
  [field: string]: unknown;
}

export interface PhoneCheck {
  /** What the user does, in the order they do it. */
  step: string;
  /** The event that proves it worked. */
  proof: string;
  /** Extra conditions on that event, and how the report words them. */
  holds?: (event: LogEvent) => boolean;
  needs?: string;
  /** An event that proves it did not. */
  disproof?: string;
}

export const PHONE_CHECKS: PhoneCheck[] = [
  {
    step: "Open Obsidian (force-quit it first if it was open) and open the onprem-jarvis panel; it says Ready",
    proof: "bridge.session.hello",
    holds: (e) => e.ready === true,
    needs: "ready=true",
  },
  {
    step: "Tap Start talking, ask a question out loud, tap Done talking",
    proof: "bridge.client.mic.recording.stopped",
    holds: (e) => Number(e.bytes) > 0,
    needs: "bytes > 0",
  },
  {
    step: "Hear the whole reply, then tap Start talking straight away and ask another question",
    proof: "bridge.client.player.reply.finished",
    // After a reply played, the iPhone's next recordings once caught almost nothing (2026-10-22).
    disproof: "bridge.client.app.recording.stalled",
  },
  {
    step: "Ask for something long, switch to another app until it is done, come back and tap Play reply",
    proof: "bridge.reply.replayed",
  },
  {
    step: "In a note, select a sentence and run “OnPrem Jarvis: Chat about the selected text” (toolbar button or command palette); type a question and send",
    // The quote travels in the typed text; the note goes with it as a file.
    proof: "bridge.client.app.turn.started",
    holds: (e) => e.mode === "text" && Number(e.files) > 0,
    needs: "mode text and files > 0",
    disproof: "bridge.turn.context.dropped",
  },
  {
    step: "Tap New session and confirm; tap Past sessions: the conversation you just had is listed, and opens",
    // `session.new` reaching the bridge; the list itself is checked in `npm run e2e`.
    proof: "bridge.voice_session.rotated",
  },
  {
    step: "Tap Add a skill, pick one, then ask something that uses it",
    proof: "bridge.client.app.turn.started",
    holds: (e) => Number(e.skills) > 0,
    needs: "skills > 0",
  },
  {
    step: "Tap Attach a file, pick a photo, wait for the chip to go solid, then type a question and send",
    // Only a phone has a photo library and the picker it opens; the browser
    // suite can set a file input but not meet iOS's own sheet.
    proof: "bridge.client.app.turn.started",
    holds: (e) => Number(e.attachments) > 0,
    needs: "attachments > 0",
  },
];

export interface CheckResult {
  check: PhoneCheck;
  passed: boolean;
  /** The proving event, or the disproving one. */
  evidence: LogEvent | null;
}

export interface PhoneReport {
  results: CheckResult[];
  /** The phone's warnings and errors, as it reported them. */
  problems: LogEvent[];
}

/** The JSON events in `lines`; anything else (startup banners) is skipped. */
export function parseLog(lines: string[]): LogEvent[] {
  const events: LogEvent[] = [];
  for (const line of lines) {
    if (!line.startsWith("{")) continue;
    try {
      const event = JSON.parse(line) as LogEvent;
      if (typeof event.event === "string") events.push(event);
    } catch {
      // A partial line; the log is written by another process.
    }
  }
  return events;
}

/** Which checks the log proves, and what the phone complained about. */
export function phoneReport(events: LogEvent[], checks: PhoneCheck[]): PhoneReport {
  const results = checks.map((check) => {
    const against = check.disproof ? events.find((e) => e.event === check.disproof) : undefined;
    if (against) return { check, passed: false, evidence: against };
    const proof = events.find((e) => e.event === check.proof && (check.holds?.(e) ?? true)) ?? null;
    return { check, passed: proof !== null, evidence: proof };
  });
  const problems = events.filter((e) => e.event.startsWith("bridge.client.") && (e.level === "WARNING" || e.level === "ERROR"));
  return { results, problems };
}

const time = (e: LogEvent) => e.ts.slice(11, 19);
const fields = (e: LogEvent) =>
  Object.entries(e)
    .filter(([k]) => !["ts", "level", "event", "logger", "trace_id", "span_id"].includes(k))
    .map(([k, v]) => `${k}=${typeof v === "string" ? v : JSON.stringify(v)}`)
    .join(" ");

/** The report as text, for the terminal. */
export function renderReport({ results, problems }: PhoneReport): string {
  const lines = results.map(({ check, passed, evidence }, i) => {
    const why = passed
      ? `${evidence!.event} at ${time(evidence!)}`
      : evidence
        ? `${evidence.event} at ${time(evidence)}: ${fields(evidence)}`
        : `no ${check.proof}${check.needs ? ` with ${check.needs}` : ""} in the log`;
    return `${passed ? "✓" : "✗"} ${i + 1}. ${check.step}\n     ${why}`;
  });
  const passed = results.filter((r) => r.passed).length;
  lines.push("", `${passed}/${results.length} passed.`);
  if (problems.length > 0) {
    lines.push("", "The phone reported:");
    for (const p of problems) lines.push(`  ${time(p)} ${p.level} ${p.event} ${fields(p)}`);
  }
  return lines.join("\n");
}
