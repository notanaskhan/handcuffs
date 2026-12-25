"""Hello handshake checks (plan.md section 3, F002 notes). Pure: bytes in, a Hello or an error code out.

Order: UTF-8 and a JSON object with no duplicate keys, then the envelope `v` (exact int) before the full
parse, so a v2 client always learns it's a version problem; then the full v1 parse; then the minor (lockstep,
F136: exactly PROTOCOL_MINOR); then the token.
Error messages are canned: nothing from the client is echoed.
"""

import json
import secrets
from typing import Any, Literal, get_args

from hc import __version__
from hc.server.token import tokens_match
from hc.wire.codec import Hello, HelloErr, HelloOk, parse
from hc.wire.common import SESSION_AGENT
from hc.wire.session import HelloErrBody, HelloOkBody, TypeName

PROTOCOL_MAJOR = 1
PROTOCOL_MINOR = 26  # lockstep with the client (F136): brain and client ship together; minors must match
ErrCode = Literal["version_mismatch", "bad_token", "malformed", "internal", "test_client"]
CANNED: dict[ErrCode, str] = {
    "version_mismatch": "protocol version not supported",
    "bad_token": "token did not match",
    "malformed": "first message must be a valid hello",
    "internal": "brain could not start the session",
    "test_client": "test build of the client refused",
}
TEST_CAPABILITY = "test_harness"  # F049 Rev 3 W1: only tools/live_harness accepts such a client


class _Duplicate(ValueError):
    pass


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    seen: dict[str, Any] = {}
    for key, value in pairs:
        if key in seen:
            raise _Duplicate("duplicate key")
        seen[key] = value
    return seen


def check_hello(line: bytes, token: str, *, allow_test_client: bool = False) -> Hello | ErrCode:
    try:
        text = line.decode("utf-8")
        obj = json.loads(text, object_pairs_hook=_no_duplicates)
    except ValueError, RecursionError:
        return "malformed"
    if not isinstance(obj, dict):
        return "malformed"
    version = obj.get("v")
    if type(version) is not int:
        return "malformed"
    if version != PROTOCOL_MAJOR:
        return "version_mismatch"
    try:
        message = parse(text)
    except ValueError:  # WireDecodeError or pydantic.ValidationError; its text echoes input, never logged
        return "malformed"
    if not isinstance(message, Hello):
        return "malformed"
    if message.body.minor != PROTOCOL_MINOR:  # F136: lockstep versions; a v1.0 client is refused cleanly
        return "version_mismatch"
    if not tokens_match(token, message.body.token):
        return "bad_token"
    if TEST_CAPABILITY in message.body.capabilities and allow_test_client is not True:
        return "test_client"  # F049 W1: a harness-built client never serves a production brain
    return message


def _id() -> str:
    return f"msg_{secrets.token_hex(12)}"


def hello_err(code: ErrCode, ts_ns: int) -> HelloErr:
    body = HelloErrBody(code=code, message=CANNED[code])
    return HelloErr(v=PROTOCOL_MAJOR, id=_id(), agent=SESSION_AGENT, ts_ns=ts_ns, type="hello_err", body=body)


def hello_ok(ticket_key: str, ts_ns: int) -> HelloOk:
    body = HelloOkBody(brain_version=__version__, minor=PROTOCOL_MINOR, types=list(get_args(TypeName)),
                       ticket_key=ticket_key)  # fmt: skip
    return HelloOk(v=PROTOCOL_MAJOR, id=_id(), agent=SESSION_AGENT, ts_ns=ts_ns, type="hello_ok", body=body)
