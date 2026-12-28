# Host role names: how the docs refer to machines

These documents used to name three specific machines. They now name three
**roles**. This file says what the roles are, why the change was made that way
rather than by find-and-replace, and where the old mapping went.

## Why roles, not names

The repository is published as a fresh public repository
(`docs/plans/completed/plan-open-source.md`, decision 1), and nothing in it may
identify the author's network or machines. A tracked test,
`tests/unit/test_no_identifying_strings.py`, is the gate.

A blind substitution would have passed that gate and ruined the docs. The
machine names were load-bearing: a sentence like "the chat model is not on
*that machine*" is only interesting because that machine is the one with the
GPU. Replacing the name with a different name keeps the sentence and loses the
reason. Replacing it with the **role** keeps the reason and makes the sentence
true for the reader's own hardware, which is the point of publishing at all.

## The roles

| Role | Written as | What it is | Why it exists |
| --- | --- | --- | --- |
| GPU host | `gpu-host`, or "the GPU host" in prose | Runs the speech service and its resident worker, holding the GPU and the `.gpu.lock` that serialises it. May also run a bridge and an agent of its own | Whisper and Qwen need CUDA |
| Relay host | `relay-host`, or "the relay host" in prose | A small always-on machine running its own bridge and its own agent, reaching the GPU host's speech over the tailnet | It is always on and the GPU host need not be; it has no GPU |
| Laptop | `laptop` | A development and client machine. Runs a browser, not a service | It is where the browser test happens |

Rules for writing them:

- **Prose takes the article**: "the GPU host", not "gpu-host", except where a
  hostname or a value is meant.
- **Hostnames are the hyphenated form**: `gpu-host.your-tailnet.ts.net`.
  `your-tailnet` is one of the placeholder labels the denylist allows.
- **A role is not a machine count.** The single-host case is the GPU host
  playing both roles; the two-host case separates them. Say which case a
  passage describes rather than implying one machine per role.
- **`SPEECH_CLIENT_NAME`** is free text that labels a bridge in the speech
  service's logs. The docs use `relay` and `gpu-host`; any short name works.
- **`BRIDGE_NAME`** is the assistant's display name on the page. The docs use
  `Relay` as the example, which is a role, not a pet name — users are expected
  to pick their own.

Setup runbooks under `deploy/` are named for the role they set up:
`GPU-HOST-SETUP.md`, `RELAY-HOST-SETUP.md`, `LAPTOP-SETUP.md`.

## Where the old mapping went

**It is deliberately not written down here.** This file is published; a table
mapping each role to the real machine would hand back exactly what the gate
exists to withhold.

The mapping lives on the maintainer's machine beside `tests/denylist-local.txt`
— the gitignored file that already holds the literal machine names, account
handle and vault name, for the same reason and with the same handling
(`tests/denylist-local.txt.example` explains the arrangement). Anyone reading
the private archive who needs to know which machine a passage was written
about will find it there.

## Scope of the scan

The denylist scans the **whole tracked tree**, with no exceptions to audit.
That was worth stating when most of the tree was not going to ship; since
decision 2 was revised on 2026-12-01 it is nearly the same tree either way.
Decision 2 as first written withheld the plans, the findings, the dated
reports and the per-machine setup runbooks, and this section argued against
keeping any list of published paths. The revision reversed both halves:
almost everything is published, the one withheld path is the publish runbook,
and the list is now written down in one place — `tests/unit/publish_set.py`,
held to the tree by `tests/unit/test_publish_set.py`. The worry that a list
would rot silently is answered by that test rather than by having no list.

What has not changed is the scan: scanning everything, published or not, still
means the gate has no exemption to reason about.

## Related

- `docs/plans/completed/plan-open-source.md` — slice 8, and the five decisions
- `tests/unit/denylist_rules.py` — what counts as an identifying string
- `docs/design/design-two-host-relay.md` — the two-role arrangement in full
