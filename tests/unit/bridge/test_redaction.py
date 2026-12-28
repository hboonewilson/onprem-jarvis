"""Tests for the redaction gate on browser-bound strings."""

from __future__ import annotations

import time

import pytest

from onprem_jarvis.bridge.redaction import REDACTED, Redactor, StreamRedactor


@pytest.mark.parametrize(
    "secret",
    [
        "sk-proj-abcdefghijklmnop1234",
        "ghp_abcdefghijklmnopqrstuvwxyz0123456789",
        "github_pat_11ABCDEFG0abcdefghijkl_mnopqrstuvwxyz",
        "xoxb-123456789012-abcdefghijkl",
        "AKIAIOSFODNN7EXAMPLE",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.c2lnbmF0dXJlLXZhbHVl",
    ],
)
def test_redact_known_token_shapes_are_removed(secret: str) -> None:
    result = Redactor().redact(f"use {secret} now")

    assert secret not in result
    assert result == f"use {REDACTED} now"


def test_redact_bearer_header_value_is_removed() -> None:
    result = Redactor().redact("Authorization: Bearer abc.def-ghi_123")

    assert "abc.def-ghi_123" not in result
    assert "Bearer" in result


@pytest.mark.parametrize(
    "text",
    [
        "password=hunter2hunter",
        "API_KEY: 'q1w2e3r4t5'",
        '"client_secret": "s3cr3tvalue"',
        "--token deadbeefcafe",
    ],
)
def test_redact_secret_named_assignments_keep_key_drop_value(text: str) -> None:
    result = Redactor().redact(text)

    for value in ("hunter2hunter", "q1w2e3r4t5", "s3cr3tvalue", "deadbeefcafe"):
        assert value not in result
    assert REDACTED in result


def test_redact_private_key_block_is_removed() -> None:
    block = (
        "-----BEGIN OPENSSH PRIVATE KEY-----\nAAAAb3Blbn\nNzaC1rZXk=\n"
        "-----END OPENSSH PRIVATE KEY-----"
    )

    result = Redactor().redact(f"key:\n{block}\ndone")

    assert "AAAAb3Blbn" not in result
    assert result == f"key:\n{REDACTED}\ndone"


def test_redact_configured_literal_is_removed_anywhere() -> None:
    redactor = Redactor(literals=["plain-gateway-token-42"])

    result = redactor.redact("token isplain-gateway-token-42here")

    assert "plain-gateway-token-42" not in result


def test_redact_blank_literals_are_ignored() -> None:
    assert Redactor(literals=["", "  "]).redact("hello") == "hello"


def test_redact_ordinary_reply_is_unchanged() -> None:
    text = "The tests passed. I updated docs/plan.md and the token count is 42."

    assert Redactor().redact(text) == text


def test_redact_hit_is_logged_without_the_secret(logs: pytest.LogCaptureFixture) -> None:
    Redactor().redact("password=hunter2hunter")

    record = next(r for r in logs.records if r.getMessage() == "bridge.redaction.applied")
    assert record.__dict__["hits"] == 1
    assert "hunter2hunter" not in logs.text


def test_redact_clean_text_logs_nothing(logs: pytest.LogCaptureFixture) -> None:
    Redactor().redact("nothing to see")

    assert "bridge.redaction.applied" not in logs.messages


#: Far above a linear scan of these sizes (milliseconds), far below the
#: quadratic-or-worse backtracking it guards against (seconds to minutes).
_LINEAR_BUDGET_S = 0.25


@pytest.mark.parametrize(
    "text",
    [
        "-" * 5000,
        "a-" * 2500,
        "token-" * 850,
        "--token" * 720,
        "password_" * 560,
        "eyJ-" * 1250,
    ],
    ids=["dashes", "word-dash", "token-dash", "flag-token", "password-underscore", "jwt-prefix"],
)
def test_redact_adversarial_runs_finish_in_linear_time(text: str) -> None:
    started = time.perf_counter()
    Redactor().redact(text)

    assert time.perf_counter() - started < _LINEAR_BUDGET_S


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("my-service-api-key=abc123def", "abc123def"),
        ("x --db-password s3cretpass", "s3cretpass"),
        ("prod.ACCESS_KEY: 'k3yvalue'", "k3yvalue"),
    ],
)
def test_redact_secret_names_inside_longer_identifiers_still_redact(text: str, value: str) -> None:
    assert value not in Redactor().redact(text)


def _stream(*deltas: str, redactor: Redactor | None = None) -> str:
    stream = StreamRedactor(redactor or Redactor())
    return "".join(stream.push(delta) for delta in deltas)


@pytest.mark.parametrize(
    ("deltas", "secret"),
    [
        (("key is sk-abcdefgh", "ijklmnopqrstu done "), "abcdefgh"),
        (("password: ", "hunter2 ok "), "hunter2"),
        (("run --tok", "en deadbeefcafe now "), "deadbeefcafe"),
        (("Bearer ", "abc.def", "-ghi_123 sent "), "abc.def"),
    ],
    ids=["token-shape", "assignment", "flag", "bearer"],
)
def test_stream_secret_split_across_deltas_is_never_released(
    deltas: tuple[str, ...], secret: str
) -> None:
    assert secret not in _stream(*deltas)


def test_stream_literal_split_across_deltas_is_never_released() -> None:
    redactor = Redactor(literals=["tok123secretvalue"])

    released = _stream("the tok123", "secretvalue is set ", redactor=redactor)

    assert "tok123" not in released
    assert released == f"the {REDACTED} is set "


def test_stream_private_key_body_is_held_until_the_block_ends() -> None:
    released = _stream(
        "here:\n-----BEGIN RSA PRIVATE KEY-----\n",
        "MIIEpAIBAAKCAQEA\n",
        "-----END RSA PRIVATE KEY-----\nthanks ",
    )

    assert "MIIE" not in released
    assert released == f"here:\n{REDACTED}\nthanks "


def test_stream_plain_text_is_released_up_to_the_last_complete_word() -> None:
    stream = StreamRedactor(Redactor())

    assert [stream.push(d) for d in ("It is ", "no", "on. Bye")] == ["It is ", "", "noon. "]


def test_stream_past_the_streaming_cap_releases_nothing_more() -> None:
    stream = StreamRedactor(Redactor(), max_chars=10)

    assert stream.push("one two ") == "one two "
    assert stream.push("three four ") == ""
    assert stream.push("five ") == ""


def test_stream_that_would_rewrite_released_text_holds_until_final(
    logs: pytest.LogCaptureFixture,
) -> None:
    stream = StreamRedactor(Redactor(literals=["open sesame"]))

    assert stream.push("say open ") == "say open "
    assert stream.push("sesame now ") == ""
    assert stream.push("more ") == ""
    assert "bridge.redaction.stream.held" in logs.messages
