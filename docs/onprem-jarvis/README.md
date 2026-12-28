# onprem-jarvis

onprem-jarvis is a self-hosted voice and text interface for an agent
(OpenClaw, or any OpenAI-compatible chat server). A browser page or the
Obsidian plug-in reaches a bridge over Tailscale; the bridge drives the agent
on its own machine and reaches a speech service (local Whisper and Qwen on
the GPU host) over HTTP. Nothing is exposed beyond the tailnet.

The public relay in `epic-voice-relay.md` is the long-range idea, not what is
built; `plan-open-source.md` assumes users already have Tailscale.

## Documents

- `spec-v0-1.md`: the v0.1 scope and its decisions. **Start here.**
- `../design/design-two-host-relay.md`: what runs on the relay host, what
  runs on the GPU host, and how one voice turn travels between them.
- `../design/design-host-role-names.md`: what the host roles mean.
- `../design/design-client-protocol.md`: the browser-to-bridge protocol.
- `review-architecture-2026-10-16.md`: module-level review, speech in detail,
  and findings.
- `epic-voice-relay.md`: the epic, feature stories and acceptance criteria.
- `findings-turn-latency.md`: where a turn's time went, measured on the GPU host.
- `guide-openai-compatible.md`: what OpenAI-compatible means, and the
  `openai` agent backend and speech client.
- `guide-gpu-speech-licenses.md`: what a reader of the GPU speech install
  downloads themselves, and under which licence. The repository redistributes
  none of it.
- `usertest-iphone-1.md`: the first iPhone user test.
- `findings-stranger-test-2026-12-10.md`: the README quickstart followed from
  the working tree alone on a Mac, and the seven places it stuck.
- `design-preservation-and-buffering.md`: sentence-preserving TTS and
  whole-reply playback, the current speech default.
- `design-tts-startup-shadow.md`: timing-only measurement of earlier playback
  starts, logged by the bridge.
- In the repo only: `tts-lifecycle-2026-10-21.md`,
  `findings-tts-continuity-2026-10-23.md`,
  `findings-sentence-tts-comparison-2026-10-23.md`,
  `research-tts-constraints-2026-10-18.md`,
  `live-tts-validation-2026-10-18.md`,
  `speech-routing-layer2-2026-10-18.md`,
  `speech-routing-layer3-2026-10-18.md`.
- Plans (`plan-*.md`) live in `docs/plans/{active,completed,parked}/`.

Some of these documents began life as notes in a personal Obsidian vault and
were mirrored into the repository by a maintainer-local script that synced
both ways from a hand-written file list. That script was deleted on
2026-11-04: **the repository is now the only copy that matters.** What
replaces it is `scripts/sync-docs.sh`, which copies `docs/` one way into
`$JARVIS_VAULT_DOCS` so the documents can be read on a phone; edits go in the
repository. The vault also holds pre-project notes and some condensed review
copies, which are not mirrored; the versions here are the complete ones.

Naming: lowercase kebab-case, starting with the type (`spec-`, `epic-`,
`review-`, `findings-`, `usertest-`, `design-`, `plan-`, `guide-`), dated
where the document is a snapshot. Documents that were once mirrored carry a
`YYYY-MM-DD_` prefix on the vault side and are wiki-linked by that name; in
the repository the prefix is dropped.
