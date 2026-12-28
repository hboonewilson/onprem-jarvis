# Proving the iOS share sheet route

**Status: parked 2026-11-16**, by the user's decision: out of scope as a
requirement. The route stays shipped and documented; only the claim that it is
*verified* is withdrawn.

Parent: [[plan-attachments]], slice 7a.

## What is shipped and what is not

The code is in and unit tested: `clients/obsidian/src/share.ts` decides which
file an `obsidian://onprem-jarvis-attach?vault=…&folder=…` link means, refuses
a path that climbs out of the vault, and `main.ts` puts it in the tray. The
same URL works on a desktop.

What is **not** proved is the iOS chain end to end: share sheet → Shortcuts →
a file written into the vault → the URL handler finding it. Nobody has run it.

## Why it left the phone check

It was step 9 of `npm run phone`. Its proof was `bridge.attachment.stored`,
which any attachment writes — so step 8's photo passed step 9, and the report
said a route had worked that nobody had touched. A check that cannot fail is
worse than no check: it reports confidence it does not have.

Removed rather than left failing, because the alternative was a step that
stays red for a feature the user does not need.

## What it would take

The proof must be unique to the handler, which means the plug-in logging an
event of its own:

1. `Controller` gains a public `log` (or a narrow `noteShared()`); it has none
   today, and `core.d.ts` would widen with it.
2. `web.app.share.attached` joins `MILESTONES` in `web/core/diagnostics.js`,
   so it ships as `bridge.client.app.share.attached`. No new field is needed;
   the allowlist already covers what it would carry.
3. `main.ts`'s `attachShared` calls it, after `shareRequest` resolves a path.
4. The step returns to `PHONE_CHECKS` pointing at that event.

Roughly an hour with the gate, tests at each layer.

**Update 2026-12-01: steps 1-3 are already done, by another plan.**
[[plan-obsidian-host-diagnostics]] gave the plug-in its own log
(`clients/obsidian/src/host_log.ts`, with `log` declared on the client in
`src/core.d.ts`), and `web.host.*` ships by prefix, so no `MILESTONES` entry is
needed either. Two events now fire only on this route: `main.ts`'s
`attachShared` logs `web.host.command.invoked` with the share action, and the
attach that follows logs `web.host.note.attached` with `action: "share"`.
So the proof the removed step lacked exists today, and what is left is step 4
alone — a line in `PHONE_CHECKS` naming one of those two events. The park
stands on the user's decision, not on the cost; the cost is now minutes.

## Pick it up when

The share sheet is a route someone actually uses, or the `obsidian://` handler
is reported broken. Until then **Attach a file** (proved, step 8) and the file
menu's *Add to Jarvis's next turn* (proved by `npm run e2e`) cover everything
it does, at the cost of opening Obsidian first.
