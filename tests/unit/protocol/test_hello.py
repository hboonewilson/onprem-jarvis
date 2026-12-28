"""`hello`: the version a client speaks, and which client it is (v12).

The identity travels once per connection so the bridge can stamp every
`client.log` line with it. These tests are the contract for what a client may
say about itself, and for what it may not: nothing that identifies the person
holding the device.
"""

from __future__ import annotations

import json

import pytest

from onprem_jarvis.core.exceptions import ProtocolError
from onprem_jarvis.protocol import PROTOCOL_VERSION, Hello, HelloPayload, parse, serialize

AGENT = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/26.0 Mobile/15E148 Safari/604.1"
)


def hello(**identity: str) -> str:
    payload = json.dumps({"v": PROTOCOL_VERSION, **identity})
    return f'{{"v": {PROTOCOL_VERSION}, "type": "hello", "payload": {payload}}}'


def test_hello_carries_the_client_its_version_its_host_and_the_os() -> None:
    """One frame says enough to tell two clients on one phone apart."""
    message = parse(
        hello(client="obsidian", client_version="0.0.20", host="obsidian/1.15.1", os="ios/26")
    )

    assert isinstance(message, Hello)
    assert (message.payload.client, message.payload.client_version) == ("obsidian", "0.0.20")
    assert (message.payload.host, message.payload.os) == ("obsidian/1.15.1", "ios/26")


def test_hello_with_only_a_version_is_still_accepted() -> None:
    """Every identity field is optional, so a client that says nothing connects."""
    message = parse(hello())

    assert isinstance(message, Hello)
    assert (message.payload.client, message.payload.client_version) == (None, None)
    assert (message.payload.host, message.payload.os) == (None, None)


def test_a_hello_omits_the_identity_fields_it_does_not_have() -> None:
    """The web page has no host app, so `host` is absent rather than empty."""
    frame = json.loads(
        serialize(Hello(payload=HelloPayload(v=PROTOCOL_VERSION, client="web", os="ios/26")))
    )

    assert frame["payload"] == {"v": PROTOCOL_VERSION, "client": "web", "os": "ios/26"}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("os", AGENT),
        ("host", AGENT),
        ("client", "Safari on Boone's iPhone"),
        ("client_version", "0.0.20 (serial F2LLD9XWQ1GH)"),
    ],
)
def test_hello_refuses_an_identity_value_long_or_free_enough_to_identify_a_person(
    field: str, value: str
) -> None:
    """Coarse platform and version only: no user agent dump, no device name."""
    with pytest.raises(ProtocolError):
        parse(hello(**{field: value}))


def test_hello_refuses_an_identity_field_it_does_not_know() -> None:
    """A field the bridge would ignore is drift, and drift is how PII arrives."""
    with pytest.raises(ProtocolError):
        parse(hello(device="iPhone 17 Pro"))
