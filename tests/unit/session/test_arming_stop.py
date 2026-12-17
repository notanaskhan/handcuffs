"""F136: ArmExchange stop handling, precedence, cancellation, the Router and the act path
(docs/sprints/F136.md Rev 2 items 7 and 10, contract section 5). Fake sleep only."""

import asyncio
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.session.arming import ARM_RESULT_TIMEOUT_S, DISARM_SEND_TIMEOUT_S, ArmExchange, ArmOutcome
from hc.wire.codec import Message
from unit.session.arming_support import FakeClient, Peer, Stopped, exchange, result, started
from unit.session.support import settle

pytestmark = pytest.mark.usefixtures("no_lost_tasks")


# --- stop and precedence -----------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_stopped_before_the_request_sends_nothing() -> None:
    flag = Stopped()
    flag.value = True
    ex, _, _ = exchange(flag)
    client = FakeClient()
    assert await ex.request(client.send, Peer()) == ArmOutcome(False, "stopped")
    assert client.sent == []


@pytest.mark.asyncio
async def test_stopped_beats_an_armed_reply() -> None:
    ex, _, flag = exchange()
    client = FakeClient()
    task = await started(ex, client)
    flag.value = True
    ex.deliver(result(client.arms()[0].id))
    assert await task == ArmOutcome(False, "stopped")
    await ex.drain()
    assert client.disarms() == ["stop"]


@pytest.mark.asyncio
async def test_stopped_beats_a_client_reason() -> None:
    ex, _, flag = exchange()
    client = FakeClient()
    task = await started(ex, client)
    flag.value = True
    ex.deliver(result(client.arms()[0].id, "refused", "secure_input"))
    assert await task == ArmOutcome(False, "stopped")
    await ex.drain()


@pytest.mark.asyncio
async def test_a_client_reason_beats_the_deadline_in_the_same_turn() -> None:
    ex, sleeper, _ = exchange()
    client = FakeClient()
    task = await started(ex, client)
    sleeper.advance(ARM_RESULT_TIMEOUT_S)
    ex.deliver(result(client.arms()[0].id, "refused", "not_trusted"))
    assert await task == ArmOutcome(False, "not_trusted")


@pytest.mark.asyncio
async def test_an_armed_reply_beats_the_deadline_in_the_same_turn() -> None:
    ex, sleeper, _ = exchange()
    client = FakeClient()
    task = await started(ex, client)
    sleeper.advance(ARM_RESULT_TIMEOUT_S)
    ex.deliver(result(client.arms()[0].id))
    assert await task == ArmOutcome(True, None)


@pytest.mark.asyncio
async def test_stopped_beats_the_deadline() -> None:
    ex, sleeper, flag = exchange()
    client = FakeClient()
    task = await started(ex, client)
    flag.value = True
    sleeper.advance(ARM_RESULT_TIMEOUT_S)
    assert await task == ArmOutcome(False, "stopped")
    await ex.drain()
    assert client.disarms() == ["stop"]


@pytest.mark.asyncio
async def test_on_stop_wakes_the_wait_at_once() -> None:
    ex, sleeper, flag = exchange()
    client = FakeClient()
    task = await started(ex, client)
    flag.value = True
    ex.on_stop()
    assert await task == ArmOutcome(False, "stopped")  # the fake clock never moved
    assert sleeper.now == 0.0 and not ex.pending
    await ex.drain()
    assert client.disarms() == ["stop"]


@pytest.mark.asyncio
async def test_on_stop_with_nothing_pending_is_a_no_op() -> None:
    ex, _, _ = exchange()
    ex.on_stop()
    assert not ex.pending


# --- cancellation ------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cancel_after_arm_was_sent_sends_one_disarm() -> None:
    """Rev 2 item 7: shielded, bounded best-effort disarm; the cancel still propagates."""
    ex, _, _ = exchange()
    client = FakeClient()
    task = await started(ex, client)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not ex.pending
    task2 = asyncio.ensure_future(ex.drain())
    await task2
    assert client.disarms() == ["error"]


@pytest.mark.asyncio
async def test_cancel_when_stopped_disarms_with_stop() -> None:
    ex, _, flag = exchange()
    client = FakeClient()
    task = await started(ex, client)
    flag.value = True
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await ex.drain()
    assert client.disarms() == ["stop"]


@pytest.mark.asyncio
async def test_a_second_cancel_cannot_kill_the_disarm() -> None:
    ex, sleeper, _ = exchange()
    client = FakeClient(mode="hang")
    task = await started(ex, client)
    task.cancel()
    await settle()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await settle()
    assert client.disarms() == ["error"]  # the disarm send was attempted despite the second cancel
    sleeper.advance(DISARM_SEND_TIMEOUT_S)
    await ex.drain()
    assert not ex.pending


# --- the Router and the act path ---------------------------------------------------------------------------


def _router(ex: ArmExchange | None) -> tuple[Any, list[Message]]:
    from hc.session.observe_once import Inbox
    from hc.session.router import Router
    from hc.session.stop import StopSwitch

    switch, sent = StopSwitch(), []  # type: ignore[var-annotated]
    r = Router(Inbox(stopped=switch.is_stopped), switch, clock=FakeClock(), arming=ex)

    async def send(message: Message) -> None:
        sent.append(message)

    r.bind(send)
    return r, sent


@pytest.mark.asyncio
async def test_router_hands_arm_result_to_the_exchange_and_replies_nothing() -> None:
    ex, _, _ = exchange()
    client = FakeClient()
    r, sent = _router(ex)
    task = await started(ex, client)
    await r.handle(result(client.arms()[0].id))
    assert await task == ArmOutcome(True, None)
    await r.handle(result("msg_0006armx"))  # unsolicited: dropped
    assert ex.dropped == 1 and sent == []


@pytest.mark.asyncio
async def test_router_without_an_exchange_ignores_arm_result() -> None:
    r, sent = _router(None)
    await r.handle(result("msg_0006armx"))
    assert sent == []


@pytest.mark.asyncio
async def test_an_armed_result_never_arms_the_dispatcher(monkeypatch: pytest.MonkeyPatch) -> None:
    """Contract § 5: arm_result{armed}, solicited or not, opens no act path: Live stays unarmed."""
    import hc.session.session as session_module
    from guardrails.action_path_drivers import DRIVERS, play, ready, rig

    ex, _, _ = exchange()
    client = FakeClient()
    client.on_arm = lambda arm: ex.deliver(result(arm.id))
    assert await ex.request(client.send, Peer()) == ArmOutcome(True, None)
    ex.deliver(result("msg_0006armx"))
    r = rig(monkeypatch, DRIVERS["planner"][0], live=True, armed=False)
    assert r.session._dispatcher._armed is session_module._never
    run = await play(r)
    assert ready(r.log) == [] and r.log.built == [] and r.log.minted == []  # the rig spies TicketIssuer.issue
    assert "act" not in run.link.types()
