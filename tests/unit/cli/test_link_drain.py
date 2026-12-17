"""F036 (F136 Rev 2 item 7): Link cleanup drains the run's ArmExchange after the stopped tasks unwind and
before the server closes, so an owed `disarm` reaches the client before its EOF; the drain is bounded."""

import asyncio
from pathlib import Path
from typing import Any

import pytest

from hc.cli.link import Link, LinkConfig
from hc.core.clock import FakeClock
from hc.session.arming import DISARM_SEND_TIMEOUT_S, ArmExchange
from hc.session.stop import StopSwitch
from hc.wire.codec import Message
from unit.session.support import FakeAsyncClock, settle


class Order:
    def __init__(self) -> None:
        self.calls: list[str] = []


class FakeServer:
    def __init__(self, order: Order) -> None:
        self.order = order

    async def close(self) -> None:
        self.order.calls.append("close")


async def link_with(order: Order, short_tmp: Path, exchange: ArmExchange) -> Link:
    async def handler(_: Any) -> None:
        return None

    link = Link(LinkConfig(run_dir=short_tmp / "run", clock=FakeClock()), "com.apple.Notes", handler,
                StopSwitch(), arming=exchange)  # fmt: skip
    link.server = FakeServer(order)  # type: ignore[assignment]
    return link


@pytest.mark.asyncio
async def test_owed_disarm_is_sent_before_the_server_closes(short_tmp: Path) -> None:
    order, sleeper = Order(), FakeAsyncClock()
    exchange = ArmExchange(clock=FakeClock(), sleep=sleeper.sleep, stopped=lambda: False)

    async def send(message: Message) -> None:
        order.calls.append(message.type)

    link = await link_with(order, short_tmp, exchange)
    exchange.disarm(send, "quit")
    await link._cleanup()
    assert order.calls == ["disarm", "close"]


@pytest.mark.asyncio
async def test_a_client_that_never_reads_cannot_hold_cleanup(short_tmp: Path) -> None:
    order, sleeper = Order(), FakeAsyncClock()
    exchange = ArmExchange(clock=FakeClock(), sleep=sleeper.sleep, stopped=lambda: False)

    async def stuck(_: Message) -> None:
        await asyncio.Event().wait()

    link = await link_with(order, short_tmp, exchange)
    exchange.disarm(stuck, "stop")
    cleanup = asyncio.ensure_future(link._cleanup())
    await settle()
    assert not cleanup.done() and order.calls == []  # waiting on the bounded disarm, server still open
    sleeper.advance(DISARM_SEND_TIMEOUT_S)
    await cleanup
    assert order.calls == ["close"]
