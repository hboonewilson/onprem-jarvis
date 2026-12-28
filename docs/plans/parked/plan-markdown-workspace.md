# Plan: a light Markdown workspace in the web app

**Status: parked 2026-10-19**, high-level only. This is the optional "fully under
our control" path. Pick it up only if the Obsidian plug-in
([[plan-obsidian-plugin]]) proves too limiting. Parent: [[plan-open-source]].

## Goal

Make the web app a seamless reader-plus-chat over the same Markdown folders,
with no fork and no editor to maintain. Obsidian, or any editor, stays the
full editor over the same files.

## Why this rather than forking an editor

**What forking would cost.** Forking Logseq, SiYuan, Trilium, Joplin or Zettlr
means maintaining an editor:

- its sync, its mobile builds, and its merges from upstream;
- likely an AGPL or GPL licence on the fork's half (check each licence
  first);
- and it doesn't lift the iOS limits (background suspension, mic rules)
  unless we also ship our own App Store app.

**What this costs instead.** The web app already has a Files tab, runs on the
phone and is entirely ours. It needs only the pieces below.

## Scope (high level)

1. **Read a note in place:** render the Markdown of a file from the Files tab.
2. **Follow `[[wikilinks]]`** and links between notes.
3. **"Chat about this note"** from the reader, and from selected text in it.
4. **Maybe light editing**, later and only after a decision on conflicts (below).

## Risks

- **Edit conflicts.** If our app and Obsidian's sync both write to the same
  files, conflicts are real. Start read-only.
- **Feature creep.** "Light" must stay light. Search, graphs, plug-ins and
  themes belong to the real editor.

## Depends on

[[plan-shared-client]] (done). The reader is part of the web shell, and the chat
comes from the shared core.

## Decision log

- 2026-10-19: Parked at creation. The user asked for high-level plans first and
  will go deeper one at a time. The Obsidian plug-in comes first.
