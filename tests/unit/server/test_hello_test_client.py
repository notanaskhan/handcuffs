"""F049 Rev 3 W1 (b): a client built for tools/live_harness says `test_harness` in its hello; a production
brain refuses it (`hello_err test_client`). Only a server built with allow_test_client=True accepts it."""

import asyncio
import json
from pathlib import Path

import pytest

from hc.server.hello import CANNED, check_hello
from hc.server.server import SessionEvent
from hc.wire.codec import Hello
from unit.server.support import running
from unit.server.test_hello import HELLO, TOKEN


def harness_line() -> bytes:
    msg = json.loads(json.dumps(HELLO))
    msg["body"]["capabilities"] = ["ax", "test_harness"]
    return (json.dumps(msg) + "\n").encode()


def test_check_hello_refuses_a_test_client_by_default() -> None:
    assert check_hello(harness_line(), TOKEN) == "test_client"
    assert CANNED["test_client"] == "test build of the client refused"


def test_only_an_explicit_true_accepts_it() -> None:
    assert isinstance(check_hello(harness_line(), TOKEN, allow_test_client=True), Hello)
    assert check_hello(harness_line(), TOKEN, allow_test_client=1) == "test_client"  # type: ignore[arg-type]


def test_the_capability_changes_nothing_else() -> None:
    plain = (json.dumps(HELLO) + "\n").encode()
    assert isinstance(check_hello(plain, TOKEN), Hello)
    assert isinstance(check_hello(plain, TOKEN, allow_test_client=True), Hello)
    assert check_hello(harness_line(), "cd" * 32) == "bad_token"  # the token is still checked first


@pytest.mark.asyncio
async def test_the_default_server_answers_test_client_and_reports_refused(short_tmp: Path) -> None:
    async with running(short_tmp / "run") as h:
        reader, writer = await h.connect()
        writer.write(harness_line())
        await writer.drain()
        reply = json.loads(await asyncio.wait_for(reader.readline(), 2))
        assert reply["type"] == "hello_err" and reply["body"]["code"] == "test_client"
        assert h.events == [SessionEvent("refused")] and h.keys_issued == []


@pytest.mark.asyncio
async def test_a_harness_server_accepts_it(short_tmp: Path) -> None:
    async with running(short_tmp / "run", allow_test_client=True) as h:
        reader, writer = await h.connect()
        writer.write(harness_line())
        await writer.drain()
        reply = json.loads(await asyncio.wait_for(reader.readline(), 2))
        assert reply["type"] == "hello_ok"
