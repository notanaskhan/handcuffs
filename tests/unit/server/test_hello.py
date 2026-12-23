"""F020: hello checks (pure)."""

import json
from typing import Any

import pytest

from hc.server.hello import CANNED, check_hello, hello_err, hello_ok
from hc.wire.codec import Hello, parse

TOKEN = "ab" * 32
HELLO: dict[str, Any] = {
    "agent": "agt_session",
    "body": {
        "capabilities": ["ax"],
        "client_version": "0.0.0",
        "minor": 15,
        "permissions": {
            "accessibility": "granted",
            "input_monitoring": "denied",
            "microphone": "denied",
            "screen_recording": "denied",
        },
        "token": TOKEN,
        "types": ["hello", "hello_ok", "hello_err"],
    },
    "id": "msg_0001hello",
    "ts_ns": 1,
    "type": "hello",
    "v": 1,
}


def line(**changes: Any) -> bytes:
    msg = json.loads(json.dumps(HELLO))
    for key, value in changes.items():
        if key in ("token", "minor"):
            msg["body"][key] = value
        elif value is ...:
            del msg[key]
        else:
            msg[key] = value
    return (json.dumps(msg) + "\n").encode()


def test_valid_hello() -> None:
    assert isinstance(check_hello(line(), TOKEN), Hello)


def test_wrong_token() -> None:
    assert check_hello(line(token="cd" * 32), TOKEN) == "bad_token"
    assert check_hello(line(token="short"), TOKEN) == "malformed"


@pytest.mark.parametrize("v", [2, 0, -1])
def test_other_major_versions(v: int) -> None:
    assert check_hello(line(v=v), TOKEN) == "version_mismatch"
    broken = json.dumps({"v": v, "type": "hello"}).encode()  # even a malformed body says version
    assert check_hello(broken, TOKEN) == "version_mismatch"


@pytest.mark.parametrize(
    "minor", [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 2147483647]
)  # F058 holds 6, F102 7, F062 8, F185 9, F186 10, F063 11, F191 12, pointer-click 13, return-smart 14, vision-core 15
def test_other_minor_versions_are_a_version_mismatch(minor: int) -> None:
    """F136 Rev 2 item 2: versions are lockstep (brain and client ship together); a v1.0 client is refused."""
    assert check_hello(line(minor=minor), TOKEN) == "version_mismatch"


@pytest.mark.parametrize("v", [..., "1", True, 1.0, None])
def test_odd_v_values_are_malformed(v: Any) -> None:
    assert check_hello(line(v=v), TOKEN) == "malformed"


MALFORMED = [
    b"\xff\xfe",
    b"[1,2]",
    b"not json",
    b'{"v":1,"v":1}',
    line(type="heartbeat"),
    line().replace(b'"type"', b'"type":"hello","type"'),
]


@pytest.mark.parametrize("raw", MALFORMED)
def test_malformed(raw: bytes) -> None:
    assert check_hello(raw, TOKEN) == "malformed"


def test_replies_are_valid_wire_messages_and_canned() -> None:
    ok = hello_ok("ef" * 32, 5)
    assert parse(ok.model_dump_json()).type == "hello_ok" and ok.body.ticket_key == "ef" * 32
    err = hello_err("bad_token", 6)
    assert err.body.message == "token did not match" and TOKEN not in err.model_dump_json()


def test_version_mismatch_text_names_no_major() -> None:
    """F036 (F136 security review e): a minor mismatch lands here too, so the text doesn't say "major"."""
    assert CANNED["version_mismatch"] == "protocol version not supported"
    assert "major" not in hello_err("version_mismatch", 1).body.message
