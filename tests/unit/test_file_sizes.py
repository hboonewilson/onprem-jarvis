"""The 300-line rule, held to the tree it applies to.

`AGENTS.md`, `CONTRIBUTING.md` and `ARCHITECTURE.md` all state it as absolute
and nothing enforced it, so on 2026-12-03 three modules under `src/` and
eleven test files were over, with no exemption written anywhere. A rule in
that state teaches a contributor to ignore the rules: they match local
practice, as `AGENTS.md` tells them to, and are corrected for it in review.

So the rule is now what the tree can keep:

- **`src/` is held to it**, with the three modules that were already over
  named below and dated. A fourth fails this test.
- **Tests are exempt.** A test file grows with the behaviours of the module
  it covers, and splitting one by line count scatters a suite that reads
  better whole -- which is the same reasoning `docs/tech-debt.md` already
  records for `protocol/codec.py`.

`ruff` cannot do this: it has no file-length rule, only `line-length`.
"""

from __future__ import annotations

from typing import Final

from doc_claims import REPO_ROOT

#: The limit the three root documents state.
LIMIT: Final = 300

#: Modules already over the limit on 2026-12-03, with their length then. They
#: are debt, recorded in `docs/tech-debt.md`, not permission for more. Shrink
#: one below its number here and lower the number; do not raise one.
GRANDFATHERED: Final = {
    "src/onprem_jarvis/protocol/payloads.py": 455,
    "src/onprem_jarvis/bridge/app.py": 352,
    "src/onprem_jarvis/bridge/session.py": 312,
}


def _lengths() -> dict[str, int]:
    """Every module under `src/`, by repository-relative path and line count."""
    return {
        str(path.relative_to(REPO_ROOT)): len(path.read_text().splitlines())
        for path in sorted((REPO_ROOT / "src").rglob("*.py"))
    }


def test_no_new_module_exceeds_the_line_limit() -> None:
    over = {
        path: length
        for path, length in _lengths().items()
        if length > LIMIT and path not in GRANDFATHERED
    }

    assert not over, (
        f"These modules are over the {LIMIT}-line limit that AGENTS.md section 4,\n"
        "CONTRIBUTING.md and ARCHITECTURE.md all state. Split one responsibility\n"
        "out, or make the case in docs/tech-debt.md and add it to\n"
        "GRANDFATHERED here with its length:\n"
        + "\n".join(f"  {path}  {length} lines" for path, length in sorted(over.items()))
    )


def test_the_grandfathered_modules_have_not_grown() -> None:
    """Debt may be repaid. It may not be topped up."""
    lengths = _lengths()
    grown = {
        path: (was, lengths[path])
        for path, was in GRANDFATHERED.items()
        if path in lengths and lengths[path] > was
    }

    assert not grown, (
        "These modules were already over the limit and have grown further.\n"
        "Being on the list is not an exemption from the rule, it is a record\n"
        "of owing it:\n"
        + "\n".join(f"  {path}  {was} -> {now} lines" for path, (was, now) in sorted(grown.items()))
    )


def test_the_grandfathered_list_names_no_module_that_is_now_within_the_limit() -> None:
    """A repaid module must leave the list, or the list stops meaning anything."""
    lengths = _lengths()
    repaid = sorted(path for path in GRANDFATHERED if path in lengths and lengths[path] <= LIMIT)

    assert not repaid, (
        "These modules are now within the limit. Remove them from\n"
        "GRANDFATHERED, and from docs/tech-debt.md:\n" + "\n".join(repaid)
    )


def test_the_grandfathered_list_names_only_modules_that_exist() -> None:
    """A deleted or renamed module must not keep its exemption."""
    lengths = _lengths()
    gone = sorted(path for path in GRANDFATHERED if path not in lengths)

    assert not gone, (
        "GRANDFATHERED names modules the tree does not hold. They were renamed\n"
        "or deleted, and the exemption outlived them:\n" + "\n".join(gone)
    )


def test_the_gate_still_has_modules_to_measure() -> None:
    """A broken glob would pass every check above in silence."""
    lengths = _lengths()

    assert len(lengths) > 100, (
        f"Found {len(lengths)} modules under src/, where about 121 are expected.\n"
        "The glob has stopped working and this gate now measures nothing."
    )
