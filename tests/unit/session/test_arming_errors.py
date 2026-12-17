"""F036 (F136 security review a, b): an error after `arm` may have gone out still owes the client a `disarm`.

(a) any non-cancel exception after the send started: the bounded disarm is scheduled before re-raising;
(b) a failed send is treated like a timeout (the write may have landed): `send_failed`, disarm "error".
Fake sleep only.
"""

import asyncio

import pytest

from hc.session.arming import DISARM_SEND_TIMEOUT_S, ArmExchange, ArmOutcome
from hc.wire.codec import Message
from unit.session.arming_support import FakeClient, Peer, exchange, result, started
from unit.session.support import settle


@pytest.mark.asyncio
@pytest.mark.usefixtures("no_lost_tasks")
async def test_send_failed_owes_a_disarm_error() -> None:
    ex, sleeper, _ = exchange()
    client = FakeClient(mode="raise")
    assert await ex.request(client.send, Peer()) == ArmOutcome(False, "send_failed")
    await settle()
    assert client.disarms() == ["error"]  # attempted (the fake raises on it too; logged by type only)
    sleeper.advance(DISARM_SEND_TIMEOUT_S)
    await ex.drain()


class Boom(RuntimeError):
    pass


@pytest.mark.asyncio
@pytest.mark.usefixtures("no_lost_tasks")
async def test_exception_after_send_disarms_then_reraises(monkeypatch: pytest.MonkeyPatch) -> None:
    ex, sleeper, _ = exchange()
    client = FakeClient()

    async def broken(*_: object) -> None:
        await settle()  # the arm write has started
        raise Boom("internal")

    monkeypatch.setattr(ArmExchange, "_wait", broken)
    with pytest.raises(Boom):
        await ex.request(client.send, Peer())
    await settle()
    assert len(client.arms()) == 1 and client.disarms() == ["error"]
    assert not ex.pending
    sleeper.advance(DISARM_SEND_TIMEOUT_S)
    await ex.drain()


@pytest.mark.asyncio
@pytest.mark.usefixtures("no_lost_tasks")
async def test_exception_while_stopped_disarms_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    ex, sleeper, flag = exchange()
    client = FakeClient()

    async def broken(*_: object) -> None:
        await settle()
        flag.value = True
        raise Boom("internal")

    monkeypatch.setattr(ArmExchange, "_wait", broken)
    with pytest.raises(Boom):
        await ex.request(client.send, Peer())
    await settle()
    assert client.disarms() == ["stop"]
    sleeper.advance(DISARM_SEND_TIMEOUT_S)
    await ex.drain()


@pytest.mark.asyncio
@pytest.mark.usefixtures("no_lost_tasks")
async def test_public_disarm_is_tracked_bounded_and_drained() -> None:
    ex, sleeper, _ = exchange()
    client = FakeClient(mode="hang")
    ex.disarm(client.send, "quit")
    await settle()
    assert client.disarms() == ["quit"]
    drained = asyncio.ensure_future(ex.drain())
    await settle()
    assert not drained.done()  # the client never reads: bounded by DISARM_SEND_TIMEOUT_S
    sleeper.advance(DISARM_SEND_TIMEOUT_S)
    await drained


def test_public_disarm_without_a_loop_never_raises() -> None:
    ex, _, _ = exchange()
    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    ex.disarm(send, "stop")  # no running loop: logged, nothing scheduled
    assert sent == []


@pytest.mark.asyncio
@pytest.mark.usefixtures("no_lost_tasks")
async def test_mismatched_reply_to_times_out_and_never_arms() -> None:
    """Mutant (g): an arm_result for another id is dropped; the request times out and owes a disarm."""
    ex, sleeper, _ = exchange()
    client = FakeClient()
    task = await started(ex, client)
    ex.deliver(result("msg_someotherarm01"))
    assert ex.dropped == 1 and not task.done()
    sleeper.advance(1.0)
    assert await task == ArmOutcome(False, "timeout")
    await settle()
    assert client.disarms() == ["error"]
    sleeper.advance(DISARM_SEND_TIMEOUT_S)
    await ex.drain()
