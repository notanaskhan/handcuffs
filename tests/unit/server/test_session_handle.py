"""F029 Rev 2 item 6: the `authenticated` SessionEvent carries the session handle (agent and send)."""

import asyncio
import json
from pathlib import Path

import pytest

from hc.server.server import SessionEvent, SessionHandle
from hc.wire.codec import parse
from unit.server.support import running, until

STOPPED = parse((Path(__file__).parents[3] / "protocol/fixtures/valid/stopped.json").read_text())


@pytest.mark.asyncio
async def test_authenticated_event_carries_a_working_send(short_tmp: Path) -> None:
    async with running(short_tmp / "run") as h:
        reader, _, _ = await h.authed()
        await until(lambda: len(h.events) == 1)
        (event,) = h.events
        assert event.kind == "authenticated"
        assert isinstance(event.handle, SessionHandle)
        assert event.handle.agent == "agt_session"
        await event.handle.send(STOPPED)
        got = json.loads(await asyncio.wait_for(reader.readline(), 2))
        assert (got["type"], got["id"]) == ("stopped", "msg_0008stopped")


@pytest.mark.asyncio
async def test_disconnected_event_has_no_handle(short_tmp: Path) -> None:
    async with running(short_tmp / "run") as h:
        _, writer, _ = await h.authed()
        writer.close()
        await until(lambda: len(h.events) == 2)
        assert h.events[1].kind == "disconnected" and h.events[1].handle is None


def test_existing_constructor_shape_still_works() -> None:
    assert SessionEvent("disconnected", "eof").handle is None


@pytest.mark.asyncio
async def test_authenticated_handle_carries_the_hello_capabilities(short_tmp: Path) -> None:
    """F035: the brain mirrors the stop tap from `hello.capabilities` (nothing else from the hello)."""
    async with running(short_tmp / "run") as h:
        await h.authed()
        await until(lambda: len(h.events) == 1)
        handle = h.events[0].handle
        assert handle is not None and handle.capabilities == frozenset({"ax"})


def test_a_handle_built_without_capabilities_has_none() -> None:
    async def send(_: object) -> None:
        return None

    handle = SessionHandle("agt_session", send)
    assert handle.capabilities == frozenset()
    assert handle == SessionHandle("agt_session", send, frozenset({"stop_tap"}))  # not part of equality
