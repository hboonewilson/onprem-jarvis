"""The brief instruction that keeps spoken replies short."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from pathlib import Path

import pytest

from onprem_jarvis.bridge.agent import AgentRequest
from onprem_jarvis.bridge.agent_openclaw import openclaw_message
from onprem_jarvis.bridge.brief import Briefing
from onprem_jarvis.bridge.config import DEFAULT_BRIEF_PROMPT
from onprem_jarvis.bridge.exceptions import AttachmentRefusedError
from onprem_jarvis.bridge.file_scan import Kind
from onprem_jarvis.bridge.file_tree import FileTrees
from onprem_jarvis.bridge.skills import SkillCatalog
from onprem_jarvis.bridge.turn_ports import TurnError
from onprem_jarvis.core.exceptions import ProtocolError
from onprem_jarvis.protocol import ErrorCode, TurnContextPayload

from .fake_turn_deps import FakeSkillSource


def context(**fields: list[str]) -> TurnContextPayload:
    return TurnContextPayload.model_validate(fields)


def message(briefing: Briefing, text: str, attached: TurnContextPayload | None = None) -> str:
    """The turn as OpenClaw receives it."""
    return openclaw_message(asyncio.run(briefing.request(text, attached)))


def test_default_brief_prompt_asks_for_one_to_three_short_sentences() -> None:
    assert "1-3" in DEFAULT_BRIEF_PROMPT
    assert DEFAULT_BRIEF_PROMPT.strip() == DEFAULT_BRIEF_PROMPT


def test_briefing_puts_attached_skills_as_references_between_prompt_and_words() -> None:
    briefing = Briefing("Be brief.", SkillCatalog(FakeSkillSource("weather", "github")))

    composed = message(briefing, "what now", context(skills=["weather", "github"]))

    assert composed == "Be brief.\n\n$weather $github\n\nwhat now"


def test_briefing_drops_skills_the_agent_cannot_use() -> None:
    briefing = Briefing("", SkillCatalog(FakeSkillSource("weather")))

    assert message(briefing, "hi", context(skills=["gone"])) == "hi"


def test_briefing_without_a_catalog_sends_no_references() -> None:
    composed = message(Briefing("Be brief."), "hi", context(skills=["weather"]))

    assert composed == "Be brief.\n\nhi"


def test_briefing_blank_words_are_refused_even_with_skills() -> None:
    briefing = Briefing("", SkillCatalog(FakeSkillSource("weather")))

    with pytest.raises(ValueError, match="no user text"):
        asyncio.run(briefing.request("  ", context(skills=["weather"])))


def files_in(**roots: dict[str, Kind]) -> FileTrees:
    trees = {f"/{name}": entries for name, entries in roots.items()}
    return FileTrees([Path(root) for root in trees], scanner=lambda root: dict(trees[str(root)]))


def test_briefing_lists_attached_files_after_skills_and_before_the_words() -> None:
    briefing = Briefing(
        "Be brief.",
        SkillCatalog(FakeSkillSource("weather")),
        files_in(repos={"a.md": "file"}, vault={"n.md": "file", "notes": "dir"}),
    )

    composed = message(
        briefing,
        "compare",
        context(
            skills=["weather"], files=["/repos/a.md", "/vault/n.md", "/vault/notes/", "/etc/x"]
        ),
    )

    assert composed == (
        "Be brief.\n\n$weather\n\nFiles and folders for this turn:\n"
        "- /repos/a.md\n- /vault/n.md\n- /vault/notes/\n\ncompare"
    )


def test_briefing_without_file_roots_lists_no_files() -> None:
    composed = message(Briefing(), "hi", context(files=["/repos/a.md"]))

    assert composed == "hi"


def test_briefing_request_keeps_the_parts_apart_for_the_backend() -> None:
    briefing = Briefing(
        "  Be brief. ",
        SkillCatalog(FakeSkillSource("weather")),
        files_in(repos={"a.md": "file"}),
    )

    request = asyncio.run(
        briefing.request("hi", context(skills=["weather"], files=["/repos/a.md"]))
    )

    assert request == AgentRequest(
        text="hi", brief="Be brief.", skills=("weather",), files=("/repos/a.md",)
    )


def test_dropped_attachments_are_counted_in_one_event(logs: pytest.LogCaptureFixture) -> None:
    briefing = Briefing(
        "", SkillCatalog(FakeSkillSource("weather")), files_in(repos={"a.md": "file"})
    )

    asyncio.run(
        briefing.request(
            "hi", context(skills=["weather", "gone"], files=["/repos/a.md", "/etc/passwd"])
        )
    )

    [dropped] = [r for r in logs.records if r.getMessage() == "bridge.turn.context.dropped"]
    assert (dropped.skills, dropped.files) == (1, 1)  # type: ignore[attr-defined]


def test_nothing_dropped_logs_nothing(logs: pytest.LogCaptureFixture) -> None:
    briefing = Briefing("", SkillCatalog(FakeSkillSource("weather")))

    asyncio.run(briefing.request("hi", context(skills=["weather"])))

    assert "bridge.turn.context.dropped" not in logs.messages


class FakeAttachments:
    """`AttachmentStore.resolve`, and what it was asked for."""

    def __init__(self, paths: dict[str, str] | None = None) -> None:
        self._paths = paths or {}
        self.asked: list[tuple[str, list[str]]] = []

    def resolve(self, session: str, ids: Sequence[str]) -> tuple[Path, ...]:
        self.asked.append((session, list(ids)))
        missing = [one for one in ids if one not in self._paths]
        if missing:
            raise ProtocolError(f"Attachment {missing[0]} is not one this bridge is holding.")
        return tuple(Path(self._paths[one]) for one in ids)


class FakeSessionKeys:
    def __init__(self, key: str = "voice-1") -> None:
        self.current = key


def test_an_attachment_reaches_the_agent_as_a_path() -> None:
    """An attachment becomes an ordinary file path at this boundary, so no
    backend needs to know attachments exist."""
    attachments = FakeAttachments({"abc123XYZ": "/srv/uploads/abc123XYZ/notes.md"})
    briefing = Briefing(attachments=attachments, sessions=FakeSessionKeys())

    request = asyncio.run(
        briefing.request("what is in this?", TurnContextPayload(attachments=["abc123XYZ"]))
    )

    assert request.files == ("/srv/uploads/abc123XYZ/notes.md",)


def test_attachments_come_after_the_referenced_files() -> None:
    """The order the user picked them in is lost either way; a stable order
    is what makes the turn record and the agent's list agree."""
    attachments = FakeAttachments({"abc123XYZ": "/srv/uploads/abc123XYZ/b.md"})
    briefing = Briefing(
        files=files_in(vault={"a.md": "file"}),
        attachments=attachments,
        sessions=FakeSessionKeys(),
    )

    request = asyncio.run(
        briefing.request(
            "both", TurnContextPayload(files=["/vault/a.md"], attachments=["abc123XYZ"])
        )
    )

    assert request.files == ("/vault/a.md", "/srv/uploads/abc123XYZ/b.md")


def test_an_attachment_is_resolved_for_the_session_the_turn_is_in() -> None:
    attachments = FakeAttachments({"abc123XYZ": "/srv/uploads/abc123XYZ/notes.md"})
    briefing = Briefing(attachments=attachments, sessions=FakeSessionKeys("voice-7"))

    asyncio.run(briefing.request("hi", TurnContextPayload(attachments=["abc123XYZ"])))

    assert attachments.asked == [("voice-7", ["abc123XYZ"])]


def test_an_unknown_attachment_ends_the_turn_rather_than_being_dropped() -> None:
    """A skill or a file the bridge cannot vouch for is dropped, because the
    turn is still answerable without it. An attachment is not: the user
    uploaded a file and asked about it, so answering without it would be a
    confident reply about something the agent never read."""
    briefing = Briefing(attachments=FakeAttachments(), sessions=FakeSessionKeys())

    with pytest.raises(TurnError) as caught:
        asyncio.run(
            briefing.request("what is in this?", TurnContextPayload(attachments=["nope1234"]))
        )

    assert caught.value.code == ErrorCode.PROTOCOL
    assert caught.value.retryable is False
    assert "not one this bridge" in str(caught.value)


def test_a_refused_attachment_ends_the_turn_with_its_own_code() -> None:
    """Over the per-turn limit is the user's business, not a defect, so the
    page can show the store's own words."""

    class Refusing:
        def resolve(self, session: str, ids: Sequence[str]) -> tuple[Path, ...]:
            raise AttachmentRefusedError("Those 3 attachments are 99 bytes together.")

    briefing = Briefing(attachments=Refusing(), sessions=FakeSessionKeys())

    with pytest.raises(TurnError) as caught:
        asyncio.run(briefing.request("hi", TurnContextPayload(attachments=["abc123XYZ"])))

    assert caught.value.code == ErrorCode.ATTACHMENT_REFUSED
    assert "99 bytes together" in str(caught.value)


def test_a_turn_with_no_attachments_never_asks_the_store() -> None:
    attachments = FakeAttachments()
    briefing = Briefing(attachments=attachments, sessions=FakeSessionKeys())

    asyncio.run(briefing.request("hi", TurnContextPayload()))

    assert attachments.asked == []


def test_attachments_are_dropped_when_the_bridge_has_no_store() -> None:
    """A client that attached something to a bridge with no store is already
    out of step with the capabilities it was told; the turn still answers."""
    briefing = Briefing()

    request = asyncio.run(briefing.request("hi", TurnContextPayload(attachments=["abc123XYZ"])))

    assert request.files == ()
