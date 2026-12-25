"""F136: the server's post-handshake filters (docs/sprints/F136.md, Rev 2 items 1 and 3).

`send` is an allow-list over BRAIN_SESSION; `_parse` keeps only CLIENT_SESSION. A client `arm` / `disarm` /
`hello` after auth is a dropped bad line; the brain can send `arm` / `disarm` and never `arm_result`.
"""

import asyncio
import json
from pathlib import Path
from typing import get_args

import pytest

from hc.server.server import SessionHandle, WrongDirection
from hc.wire.codec import Message, parse
from hc.wire.directions import BRAIN_SESSION, CLIENT_SESSION
from hc.wire.session import TypeName
from unit.server.support import heartbeat_line, line, running, until

VALID = Path(__file__).parents[3] / "protocol/fixtures/valid"


def fixture_line(type_name: str) -> bytes:
    path = next(p for p in sorted(VALID.glob("*.json")) if p.stem.split("--")[0] == type_name)
    return path.read_bytes()


def message(type_name: str) -> Message:
    return parse(fixture_line(type_name))


def test_session_filters_have_the_expected_members() -> None:
    assert {"arm", "disarm"} <= BRAIN_SESSION and "arm_result" not in BRAIN_SESSION
    assert "arm_result" in CLIENT_SESSION and not {"arm", "disarm", "hello"} & CLIENT_SESSION
    assert not {"hello", "hello_ok", "hello_err"} & (BRAIN_SESSION | CLIENT_SESSION)


@pytest.mark.asyncio
@pytest.mark.parametrize("type_name", sorted(BRAIN_SESSION))
async def test_send_writes_every_brain_session_type(short_tmp: Path, type_name: str) -> None:
    async with running(short_tmp / "run") as h:
        reader, _, _ = await h.authed()
        sent = message(type_name)
        if type_name in ("act", "bring_forward", "input"):
            h.server.outbox.put(
                sent
            )  # F049/F053/vision-core: only a ticketed message the dispatcher put there
        await h.server.send(sent)
        got = await asyncio.wait_for(reader.readline(), 2)
        assert got == fixture_line(type_name)  # one canonical line, byte for byte


@pytest.mark.asyncio
@pytest.mark.parametrize("type_name", sorted(set(get_args(TypeName)) - BRAIN_SESSION))
async def test_send_refuses_every_other_type_and_writes_nothing(short_tmp: Path, type_name: str) -> None:
    async with running(short_tmp / "run") as h:
        reader, _, _ = await h.authed()
        with pytest.raises(WrongDirection):
            await h.server.send(message(type_name))
        await h.server.send(message("stopped"))  # the next line on the socket is the allowed one
        got = json.loads(await asyncio.wait_for(reader.readline(), 2))
        assert got["type"] == "stopped"


@pytest.mark.asyncio
@pytest.mark.parametrize("type_name", ["arm", "disarm", "hello"])
async def test_client_arm_disarm_and_hello_after_auth_are_bad_lines(short_tmp: Path, type_name: str) -> None:
    async with running(short_tmp / "run") as h:
        _, writer, _ = await h.authed()
        bad = line() if type_name == "hello" else fixture_line(type_name)
        writer.write(bad * 15 + heartbeat_line())
        await writer.drain()
        await until(lambda: len(h.got) == 1)
        assert [m.type for m in h.got] == ["heartbeat"]  # never reached the handler
        writer.write(bad * 16)
        await writer.drain()
        await until(lambda: len(h.events) == 2)
        assert h.events[1].reason == "bad_lines"  # each one counted


@pytest.mark.asyncio
async def test_client_arm_result_reaches_the_handler_and_is_not_a_bad_line(short_tmp: Path) -> None:
    async with running(short_tmp / "run") as h:
        _, writer, _ = await h.authed()
        writer.write(fixture_line("arm_result") * 20)
        await writer.drain()
        await until(lambda: len(h.got) == 20)
        assert {m.type for m in h.got} == {"arm_result"}
        assert len(h.events) == 1  # still connected


@pytest.mark.asyncio
async def test_handle_carries_the_hello_minor_and_types(short_tmp: Path) -> None:
    async with running(short_tmp / "run") as h:
        await h.authed()
        await until(lambda: len(h.events) == 1)
        handle = h.events[0].handle
        assert handle is not None
        assert handle.minor == 28
        assert handle.types == frozenset({"hello", "hello_ok", "hello_err"})


def test_a_handle_built_without_hello_data_cannot_arm() -> None:
    async def send(_: object) -> None:
        return None

    handle = SessionHandle("agt_session", send)
    assert handle.minor == 0 and handle.types == frozenset()
    assert handle == SessionHandle("agt_session", send, minor=1, types=frozenset({"arm_result"}))


@pytest.mark.asyncio
async def test_send_consults_the_allow_list_itself(short_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A type missing from BRAIN_SESSION is refused even if no deny-list names it: a new type is closed by
    default (Rev 2 item 3)."""
    import hc.server.server as server_module

    monkeypatch.setattr(server_module, "BRAIN_SESSION", BRAIN_SESSION - {"overlay"})
    async with running(short_tmp / "run") as h:
        await h.authed()
        with pytest.raises(WrongDirection):
            await h.server.send(message("overlay"))
