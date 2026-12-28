"""Behavior of the attachment store: what lands on disk, and what is refused.

The store holds real user files, so most of these tests are about the limits
and about never trusting a name. The `<id>/` directory is what makes a name
collision or a traversal impossible; the sanitiser is for legibility, so the
agent sees `report.pdf` rather than an opaque id.
"""

from __future__ import annotations

import stat
from pathlib import Path

import pytest

from onprem_jarvis.bridge.attachment_limits import AttachmentLimits
from onprem_jarvis.bridge.attachment_names import safe_name
from onprem_jarvis.bridge.attachment_records import new_id
from onprem_jarvis.bridge.attachment_store import AttachmentStore
from onprem_jarvis.bridge.exceptions import AttachmentRefusedError
from onprem_jarvis.core.exceptions import ProtocolError
from onprem_jarvis.protocol import AttachmentHeader

SESSION = "voice-1"
OTHER = "voice-2"


def store(tmp_path: Path, **limits: int) -> AttachmentStore:
    ids = iter(f"id{n:06d}" for n in range(1, 1000))
    return AttachmentStore(
        tmp_path / "attachments",
        limits=AttachmentLimits(**limits) if limits else AttachmentLimits(),
        new_id=lambda: next(ids),
    )


def upload(shop: AttachmentStore, data: bytes, *, name: str = "notes.md", session: str = SESSION):
    accepted = shop.offer(session, name=name, declared_bytes=len(data))
    shop.write(accepted.id, 0, data)
    return shop.finish(accepted.id, final_seq=0)


# --- what lands on disk ---


def test_an_upload_lands_under_its_own_id_directory(tmp_path: Path) -> None:
    shop = store(tmp_path)

    stored = upload(shop, b"# hello")

    assert stored.path.read_bytes() == b"# hello"
    assert stored.path.parent.name == stored.id
    assert stored.path.name == "notes.md"
    assert stored.bytes == 7


def test_the_file_is_readable_by_nobody_else(tmp_path: Path) -> None:
    """It is the user's file, on a machine the agent shares."""
    shop = store(tmp_path)

    stored = upload(shop, b"secret")

    assert stat.S_IMODE(stored.path.stat().st_mode) == 0o600
    assert stat.S_IMODE(stored.path.parent.stat().st_mode) == 0o700


def test_the_root_is_created_closed_rather_than_widened_later(tmp_path: Path) -> None:
    root = tmp_path / "attachments"
    AttachmentStore(root, new_id=lambda: "id000001")

    assert stat.S_IMODE(root.stat().st_mode) == 0o700


def test_chunks_are_written_in_order_and_concatenated(tmp_path: Path) -> None:
    shop = store(tmp_path)
    accepted = shop.offer(SESSION, name="a.bin", declared_bytes=9)

    shop.write(accepted.id, 0, b"abc")
    shop.write(accepted.id, 1, b"def")
    shop.write(accepted.id, 2, b"ghi")
    stored = shop.finish(accepted.id, final_seq=2)

    assert stored.path.read_bytes() == b"abcdefghi"


def test_an_upload_of_nothing_is_still_an_upload(tmp_path: Path) -> None:
    shop = store(tmp_path)

    stored = upload(shop, b"")

    assert stored.bytes == 0
    assert stored.path.read_bytes() == b""


# --- the name is never trusted ---


@pytest.mark.parametrize(
    ("offered", "expected"),
    [
        ("notes.md", "notes.md"),
        ("../../etc/passwd", "passwd"),
        ("/etc/shadow", "shadow"),
        ("..", "attachment"),
        (".", "attachment"),
        ("...", "attachment"),
        ("   ", "attachment"),
        ("C:\\Windows\\win.ini", "win.ini"),
        ("a/b/c/report.pdf", "report.pdf"),
        ("with\x00nul.txt", "withnul.txt"),
        ("with\nnewline.txt", "withnewline.txt"),
        ("-leading-dash.txt", "-leading-dash.txt"),
        (".hidden", ".hidden"),
        ("рапорт.pdf", "рапорт.pdf"),
        ("emoji \U0001f600.png", "emoji \U0001f600.png"),
    ],
)
def test_a_name_is_reduced_to_something_a_filesystem_can_hold(offered: str, expected: str) -> None:
    assert safe_name(offered) == expected


def test_a_very_long_name_keeps_its_extension(tmp_path: Path) -> None:
    """A name is cut to fit, from the middle: the suffix is how the agent and
    the user both recognise what a file is."""
    name = safe_name(f"{'a' * 400}.pdf")

    assert name.endswith(".pdf")
    assert len(name) <= 120


def test_a_long_name_with_no_extension_is_simply_cut() -> None:
    assert len(safe_name("b" * 400)) <= 120


def test_a_suffix_so_long_it_is_not_a_suffix_is_not_kept() -> None:
    """`archive.averyveryverylongpretendextension` is a name, not a suffix."""
    name = safe_name("c" * 200 + "." + "d" * 100)

    assert len(name) <= 120


def test_two_files_of_the_same_name_do_not_collide(tmp_path: Path) -> None:
    """The `<id>/` directory is what guarantees this, not the name."""
    shop = store(tmp_path)

    first = upload(shop, b"one", name="notes.md")
    second = upload(shop, b"two", name="notes.md")

    assert first.path != second.path
    assert first.path.read_bytes() == b"one"
    assert second.path.read_bytes() == b"two"


def test_the_stored_name_is_reported_back_so_a_chip_can_show_it(tmp_path: Path) -> None:
    shop = store(tmp_path)

    stored = upload(shop, b"x", name="../../etc/passwd")

    assert stored.name == "passwd"


def test_nothing_can_be_written_outside_the_root(tmp_path: Path) -> None:
    shop = store(tmp_path)

    stored = upload(shop, b"x", name="../../../escape.txt")

    assert stored.path.resolve().is_relative_to((tmp_path / "attachments").resolve())


# --- the limits ---


def test_a_file_over_the_per_file_limit_is_refused_on_its_declared_size(tmp_path: Path) -> None:
    """Refused before a byte moves, which is the point of the offer."""
    shop = store(tmp_path, max_bytes=10)

    with pytest.raises(AttachmentRefusedError, match="25 bytes"):
        shop.offer(SESSION, name="big.bin", declared_bytes=25)

    assert list((tmp_path / "attachments").iterdir()) == []


def test_a_client_that_understated_its_size_is_cut_off_mid_upload(tmp_path: Path) -> None:
    """The declared size is a pre-check, not the check. The running total is
    the backstop, exactly as `speech/body_limit.py` keeps the handlers' own."""
    shop = store(tmp_path, max_bytes=10)
    accepted = shop.offer(SESSION, name="lied.bin", declared_bytes=1)

    with pytest.raises(AttachmentRefusedError, match="over"):
        shop.write(accepted.id, 0, b"x" * 11)


def test_an_upload_cut_off_mid_way_leaves_nothing_resolvable(tmp_path: Path) -> None:
    shop = store(tmp_path, max_bytes=10)
    accepted = shop.offer(SESSION, name="lied.bin", declared_bytes=1)
    with pytest.raises(AttachmentRefusedError):
        shop.write(accepted.id, 0, b"x" * 11)

    with pytest.raises(ProtocolError):
        shop.resolve(SESSION, [accepted.id])


def test_more_open_uploads_than_the_store_allows_are_refused(tmp_path: Path) -> None:
    """An offer costs a directory; a client that only ever offers must stop."""
    shop = store(tmp_path, max_open=2)
    shop.offer(SESSION, name="a", declared_bytes=1)
    shop.offer(SESSION, name="b", declared_bytes=1)

    with pytest.raises(AttachmentRefusedError, match="at once"):
        shop.offer(SESSION, name="c", declared_bytes=1)


def test_a_finished_upload_no_longer_counts_as_open(tmp_path: Path) -> None:
    shop = store(tmp_path, max_open=1)
    upload(shop, b"x")

    shop.offer(SESSION, name="next", declared_bytes=1)


def test_a_store_over_its_total_size_refuses_the_next_offer(tmp_path: Path) -> None:
    shop = store(tmp_path, max_store_bytes=10)
    upload(shop, b"x" * 8)

    with pytest.raises(AttachmentRefusedError, match="room"):
        shop.offer(SESSION, name="next", declared_bytes=8)


# --- resolving ids for a turn ---


def test_resolve_turns_ids_into_paths_in_the_order_given(tmp_path: Path) -> None:
    shop = store(tmp_path)
    first = upload(shop, b"one", name="a.md")
    second = upload(shop, b"two", name="b.md")

    assert shop.resolve(SESSION, [second.id, first.id]) == (second.path, first.path)


def test_resolve_of_an_unknown_id_is_refused(tmp_path: Path) -> None:
    shop = store(tmp_path)

    with pytest.raises(ProtocolError, match="not one this bridge"):
        shop.resolve(SESSION, ["id999999"])


def test_resolve_of_another_sessions_upload_is_refused(tmp_path: Path) -> None:
    """An id is scoped to the session that uploaded it, so a stale page cannot
    reach into a conversation the user has since ended."""
    shop = store(tmp_path)
    stored = upload(shop, b"x", session=OTHER)

    with pytest.raises(ProtocolError, match="not one this bridge"):
        shop.resolve(SESSION, [stored.id])


def test_resolve_of_an_unfinished_upload_is_refused(tmp_path: Path) -> None:
    shop = store(tmp_path)
    accepted = shop.offer(SESSION, name="half.bin", declared_bytes=10)
    shop.write(accepted.id, 0, b"half")

    with pytest.raises(ProtocolError, match="still arriving"):
        shop.resolve(SESSION, [accepted.id])


def test_a_turn_over_the_total_byte_limit_is_refused(tmp_path: Path) -> None:
    shop = store(tmp_path, max_turn_bytes=10)
    first = upload(shop, b"x" * 6, name="a")
    second = upload(shop, b"x" * 6, name="b")

    with pytest.raises(AttachmentRefusedError, match="together"):
        shop.resolve(SESSION, [first.id, second.id])


def test_named_describes_each_upload_for_a_page_that_was_not_there(tmp_path: Path) -> None:
    shop = store(tmp_path)
    stored = upload(shop, b"hello", name="notes.md")

    assert shop.named(SESSION, [stored.id]) == ((stored.id, "notes.md", 5),)


def test_named_skips_an_id_it_no_longer_holds(tmp_path: Path) -> None:
    """A record outlives the files it names, and a chip with no name is
    better than a turn record that cannot be sent at all."""
    shop = store(tmp_path)
    stored = upload(shop, b"hello")
    shop.forget_session(SESSION)

    assert shop.named(SESSION, [stored.id]) == ()


# --- what is deleted, and when ---


def test_ending_a_session_deletes_its_uploads(tmp_path: Path) -> None:
    shop = store(tmp_path)
    mine = upload(shop, b"x", session=SESSION)
    theirs = upload(shop, b"y", session=OTHER)

    shop.forget_session(SESSION)

    assert not mine.path.exists()
    assert theirs.path.exists()


def test_ending_a_session_also_drops_an_upload_still_arriving(tmp_path: Path) -> None:
    shop = store(tmp_path)
    accepted = shop.offer(SESSION, name="half.bin", declared_bytes=10)
    shop.write(accepted.id, 0, b"half")

    shop.forget_session(SESSION)

    with pytest.raises(ProtocolError):
        shop.write(accepted.id, 1, b"more")


def test_the_startup_sweep_removes_what_a_killed_bridge_left_behind(tmp_path: Path) -> None:
    """The index is in memory, so a bridge that was killed mid-session knows
    nothing about the files it left. Trusting the last run to have cleaned up
    after itself is exactly what it cannot do."""
    root = tmp_path / "attachments"
    (root / "id000001").mkdir(parents=True)
    (root / "id000001" / "orphan.pdf").write_bytes(b"left behind")
    (root / "stray").write_bytes(b"not even a directory")

    removed = AttachmentStore(root, new_id=lambda: "x").sweep()

    assert removed == 2
    assert list(root.iterdir()) == []


def test_the_sweep_leaves_a_root_that_was_already_empty_alone(tmp_path: Path) -> None:
    shop = store(tmp_path)

    assert shop.sweep() == 0


# --- writing, out of order and after the end ---


def test_a_chunk_out_of_sequence_is_refused_rather_than_buffered(tmp_path: Path) -> None:
    """A WebSocket delivers frames in order, so an out-of-order seq is a bug
    or a forgery. Buffering 25 MB in memory to tolerate a reordering that
    cannot happen is the waste the store exists to avoid -- which is why this
    differs from `AudioBuffer`, whose recordings are small and in memory."""
    shop = store(tmp_path)
    accepted = shop.offer(SESSION, name="a.bin", declared_bytes=6)
    shop.write(accepted.id, 0, b"abc")

    with pytest.raises(ProtocolError, match="out of order"):
        shop.write(accepted.id, 2, b"ghi")


def test_a_repeated_chunk_is_refused(tmp_path: Path) -> None:
    shop = store(tmp_path)
    accepted = shop.offer(SESSION, name="a.bin", declared_bytes=6)
    shop.write(accepted.id, 0, b"abc")

    with pytest.raises(ProtocolError, match="out of order"):
        shop.write(accepted.id, 0, b"abc")


def test_a_chunk_for_an_unknown_upload_is_refused(tmp_path: Path) -> None:
    shop = store(tmp_path)

    with pytest.raises(ProtocolError, match="not one this bridge"):
        shop.write("id999999", 0, b"x")


def test_a_chunk_after_the_upload_finished_is_refused(tmp_path: Path) -> None:
    shop = store(tmp_path)
    stored = upload(shop, b"done")

    with pytest.raises(ProtocolError):
        shop.write(stored.id, 1, b"more")


def test_finishing_before_the_last_chunk_arrived_is_refused(tmp_path: Path) -> None:
    shop = store(tmp_path)
    accepted = shop.offer(SESSION, name="a.bin", declared_bytes=6)
    shop.write(accepted.id, 0, b"abc")

    with pytest.raises(ProtocolError, match="incomplete"):
        shop.finish(accepted.id, final_seq=5)


def test_finishing_an_unknown_upload_is_refused(tmp_path: Path) -> None:
    shop = store(tmp_path)

    with pytest.raises(ProtocolError, match="not one this bridge"):
        shop.finish("id999999", final_seq=0)


def test_the_root_is_where_a_runbook_can_point(tmp_path: Path) -> None:
    shop = store(tmp_path)

    assert shop.root == tmp_path / "attachments"


def test_forgetting_a_session_that_had_nothing_is_quiet(tmp_path: Path) -> None:
    shop = store(tmp_path)

    shop.forget_session("never-used")


def test_a_generated_id_is_one_the_protocol_accepts(tmp_path: Path) -> None:
    """The store issues ids and the protocol validates them, so a mismatch
    would refuse every binary frame for a file that uploaded fine."""
    for _ in range(50):
        AttachmentHeader(id=new_id(), seq=0)


def test_two_generated_ids_differ(tmp_path: Path) -> None:
    assert len({new_id() for _ in range(100)}) == 100
