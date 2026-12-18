"""F049 (F048 security note, contract § 1.2): the server writes an `act` only if it came from the outbox,
byte-identical, once; a disconnect clears the outbox. A real BrainServer on a temp socket, offline."""

import asyncio
import json
from pathlib import Path

import pytest

from hc.server.server import WrongDirection
from hc.wire.codec import Act, BringForward, parse
from unit.server.support import running
from unit.server.test_directions import fixture_line


def an_act() -> Act:
    message = parse(fixture_line("act"))
    assert isinstance(message, Act)
    return message


@pytest.mark.asyncio
async def test_an_act_not_in_the_outbox_is_refused_and_nothing_is_written(short_tmp: Path) -> None:
    async with running(short_tmp / "run") as h:
        reader, _, _ = await h.authed()
        with pytest.raises(WrongDirection):
            await h.server.send(an_act())
        await h.server.send(parse(fixture_line("stopped")))
        assert json.loads(await asyncio.wait_for(reader.readline(), 2))["type"] == "stopped"


@pytest.mark.asyncio
async def test_an_outbox_act_is_written_once(short_tmp: Path) -> None:
    async with running(short_tmp / "run") as h:
        reader, _, _ = await h.authed()
        act = an_act()
        h.server.outbox.put(act)
        await h.server.send(act)
        assert json.loads(await asyncio.wait_for(reader.readline(), 2))["type"] == "act"
        with pytest.raises(WrongDirection):
            await h.server.send(act)  # a second send of the same act


@pytest.mark.asyncio
async def test_an_act_changed_after_it_was_built_is_refused(short_tmp: Path) -> None:
    async with running(short_tmp / "run") as h:
        await h.authed()
        act = an_act()
        h.server.outbox.put(act)
        changed = act.model_copy(update={"body": act.body.model_copy(update={"gen": act.body.gen + 1})})
        with pytest.raises(WrongDirection):
            await h.server.send(changed)
        assert len(h.server.outbox) == 1  # the real one is still there, unburned


@pytest.mark.asyncio
async def test_a_disconnect_clears_the_outbox(short_tmp: Path) -> None:
    async with running(short_tmp / "run") as h:
        _, writer, _ = await h.authed()
        h.server.outbox.put(an_act())
        writer.close()
        async with asyncio.timeout(2):
            while len(h.server.outbox):
                await asyncio.sleep(0.005)


def a_bring_forward() -> BringForward:
    message = parse(fixture_line("bring_forward"))
    assert isinstance(message, BringForward)
    return message


@pytest.mark.asyncio
async def test_bring_forward_not_from_outbox_refused(short_tmp: Path) -> None:
    """F053: a bring_forward is written only from the outbox, like an act (it was written unchecked)."""
    async with running(short_tmp / "run") as h:
        reader, _, _ = await h.authed()
        with pytest.raises(WrongDirection):
            await h.server.send(a_bring_forward())
        await h.server.send(parse(fixture_line("stopped")))
        assert json.loads(await asyncio.wait_for(reader.readline(), 2))["type"] == "stopped"


@pytest.mark.asyncio
async def test_bring_forward_from_outbox_written_once(short_tmp: Path) -> None:
    async with running(short_tmp / "run") as h:
        reader, _, _ = await h.authed()
        message = a_bring_forward()
        h.server.outbox.put(message)
        await h.server.send(message)
        assert json.loads(await asyncio.wait_for(reader.readline(), 2))["type"] == "bring_forward"
        with pytest.raises(WrongDirection):
            await h.server.send(message)
