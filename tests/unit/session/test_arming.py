"""F136: ArmExchange, the brain half of the arm handshake (docs/sprints/F136.md and its Rev 2).

Fail closed: armed only for a matching `arm_result{armed}` within one 1 s deadline (measured from before the
send) with no stop; everything else is refused. Precedence: stopped > the client's reason > timeout. Fake
sleep only: nothing here waits on real time.
"""

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.session.arming import (
    ARM_RESULT_TIMEOUT_S,
    DISARM_SEND_TIMEOUT_S,
    ArmExchange,
    ArmOutcome,
)
from hc.wire.codec import Arm, ArmResult, Disarm, Message, dump, parse
from unit.session.support import FakeAsyncClock, settle

pytestmark = pytest.mark.usefixtures("no_lost_tasks")
VALID = Path(__file__).parents[3] / "protocol/fixtures/valid"


@dataclass
class Peer:
    minor: int = 1
    types: frozenset[str] = frozenset({"arm_result", "hello"})


class Stopped:
    def __init__(self) -> None:
        self.value = False

    def __call__(self) -> bool:
        return self.value


@dataclass
class FakeClient:
    """Records what the brain sends. `mode`: ok (returns at once), hang (never returns), raise."""

    mode: str = "ok"
    sent: list[Message] = field(default_factory=list)
    on_arm: Callable[[Arm], None] | None = None

    async def send(self, message: Message) -> None:
        self.sent.append(message)
        if isinstance(message, Arm) and self.on_arm is not None:
            self.on_arm(message)
        if self.mode == "hang":
            await asyncio.Event().wait()
        if self.mode == "raise":
            raise ConnectionResetError("gone")

    def arms(self) -> list[Arm]:
        return [m for m in self.sent if isinstance(m, Arm)]

    def disarms(self) -> list[str]:
        return [m.body.reason for m in self.sent if isinstance(m, Disarm)]


def result(arm_id: str, status: str = "armed", reason: str | None = None, agent: str = "agt_session") -> ArmResult:
    data: dict[str, Any] = json.loads((VALID / "arm_result--armed.json").read_text())
    data["body"] = {"reply_to": arm_id, "status": status, "reason": reason}
    data["agent"] = agent
    message = parse(json.dumps(data))
    assert isinstance(message, ArmResult)
    return message


def exchange(stopped: Stopped | None = None) -> tuple[ArmExchange, FakeAsyncClock, Stopped]:
    sleeper, flag = FakeAsyncClock(), stopped or Stopped()
    return ArmExchange(clock=FakeClock(), sleep=sleeper.sleep, stopped=flag), sleeper, flag


async def started(ex: ArmExchange, client: FakeClient, peer: Peer | None = None) -> asyncio.Task[ArmOutcome]:
    task = asyncio.ensure_future(ex.request(client.send, peer or Peer()))
    await settle()
    return task


# --- the happy path and the wire --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_matching_armed_result_arms() -> None:
    ex, _, _ = exchange()
    client = FakeClient()
    task = await started(ex, client)
    (arm,) = client.arms()
    assert arm.agent == "agt_session" and arm.body.model_dump() == {}
    assert ex.pending
    ex.deliver(result(arm.id))
    assert await task == ArmOutcome(True, None)
    assert not ex.pending and client.disarms() == []


@pytest.mark.asyncio
async def test_arm_and_disarm_messages_are_canonical_session_messages() -> None:
    ex, _, _ = exchange()
    for message in (ex.disarm_message("error"), ex.disarm_message("stop")):
        assert parse(dump(message)) == message and message.agent == "agt_session"


@pytest.mark.asyncio
async def test_a_result_delivered_inside_send_is_not_lost() -> None:
    """Rev 2 item 5: the slot exists before `send` is called."""
    ex, _, _ = exchange()
    client = FakeClient()
    client.on_arm = lambda arm: ex.deliver(result(arm.id))
    assert await ex.request(client.send, Peer()) == ArmOutcome(True, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["stop_tap_unhealthy", "secure_input", "stopped", "not_trusted", "unavailable"])
async def test_each_client_refusal_is_refused_with_its_reason_and_no_disarm(reason: str) -> None:
    ex, _, _ = exchange()
    client = FakeClient()
    task = await started(ex, client)
    ex.deliver(result(client.arms()[0].id, "refused", reason))
    assert await task == ArmOutcome(False, reason)  # type: ignore[arg-type]
    await settle()
    assert client.disarms() == []


# --- fail closed: silence, lateness, strangers -------------------------------------------------------------


@pytest.mark.asyncio
async def test_no_reply_is_refused_at_one_second_then_disarm() -> None:
    ex, sleeper, _ = exchange()
    client = FakeClient()
    task = await started(ex, client)
    sleeper.advance(ARM_RESULT_TIMEOUT_S - 0.001)
    await settle()
    assert not task.done() and ex.pending
    sleeper.advance(0.001)
    assert await task == ArmOutcome(False, "timeout")
    assert not ex.pending
    await ex.drain()
    assert client.disarms() == ["error"] and len(client.arms()) == 1


@pytest.mark.asyncio
async def test_a_send_that_never_returns_is_refused_at_one_second() -> None:
    """Rev 2 item 4: one deadline covers the send and the reply; the disarm is bounded too."""
    ex, sleeper, _ = exchange()
    client = FakeClient(mode="hang")
    task = await started(ex, client)
    sleeper.advance(ARM_RESULT_TIMEOUT_S)
    assert await task == ArmOutcome(False, "timeout")
    assert not ex.pending
    drain = asyncio.ensure_future(ex.drain())
    await settle()
    assert not drain.done()  # the disarm send hangs too
    sleeper.advance(DISARM_SEND_TIMEOUT_S)
    await drain
    assert client.disarms() == ["error"]


@pytest.mark.asyncio
async def test_late_reply_is_dropped() -> None:
    ex, sleeper, _ = exchange()
    client = FakeClient()
    task = await started(ex, client)
    sleeper.advance(ARM_RESULT_TIMEOUT_S)
    assert await task == ArmOutcome(False, "timeout")
    ex.deliver(result(client.arms()[0].id))
    assert ex.dropped == 1 and not ex.pending
    await ex.drain()


@pytest.mark.asyncio
async def test_a_stale_reply_never_arms_a_newer_request() -> None:
    """Rev 2 item 6: A times out, B is sent, A's armed reply arrives: dropped; B decides on its own reply."""
    ex, sleeper, _ = exchange()
    client = FakeClient()
    first = await started(ex, client)
    sleeper.advance(ARM_RESULT_TIMEOUT_S)
    assert await first == ArmOutcome(False, "timeout")
    await ex.drain()
    second = await started(ex, client)
    a, b = client.arms()
    ex.deliver(result(a.id))
    await settle()
    assert not second.done() and ex.dropped == 1
    ex.deliver(result(b.id, "refused", "secure_input"))
    assert await second == ArmOutcome(False, "secure_input")


@pytest.mark.asyncio
async def test_wrong_reply_to_is_ignored_and_times_out() -> None:
    ex, sleeper, _ = exchange()
    client = FakeClient()
    task = await started(ex, client)
    ex.deliver(result("msg_somethingelse"))
    await settle()
    assert not task.done()
    sleeper.advance(ARM_RESULT_TIMEOUT_S)
    assert await task == ArmOutcome(False, "timeout")
    await ex.drain()


@pytest.mark.asyncio
async def test_first_result_wins() -> None:
    ex, _, _ = exchange()
    client = FakeClient()
    task = await started(ex, client)
    arm_id = client.arms()[0].id
    ex.deliver(result(arm_id, "refused", "not_trusted"))
    ex.deliver(result(arm_id))
    assert await task == ArmOutcome(False, "not_trusted")
    assert ex.dropped == 1


@pytest.mark.asyncio
async def test_unsolicited_result_is_dropped_and_never_raises() -> None:
    ex, _, _ = exchange()
    ex.deliver(result("msg_0006armx"))
    assert ex.dropped == 1 and not ex.pending


# --- peer, send failure, busy ------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("peer", [Peer(minor=0), Peer(types=frozenset({"hello"}))], ids=["v1.0", "no-arm_result"])
async def test_a_peer_without_arm_result_is_refused_without_sending(peer: Peer) -> None:
    ex, _, _ = exchange()
    client = FakeClient()
    assert await ex.request(client.send, peer) == ArmOutcome(False, "peer_unsupported")
    assert client.sent == []


@pytest.mark.asyncio
async def test_a_default_session_handle_cannot_arm() -> None:
    from hc.server.server import SessionHandle

    client = FakeClient()
    ex, _, _ = exchange()
    assert await ex.request(client.send, SessionHandle("agt_session", client.send)) == ArmOutcome(
        False, "peer_unsupported"
    )
    assert client.sent == []


@pytest.mark.asyncio
async def test_send_failure_is_refused_and_nothing_pending() -> None:
    ex, _, _ = exchange()
    client = FakeClient(mode="raise")
    assert await ex.request(client.send, Peer()) == ArmOutcome(False, "send_failed")
    assert not ex.pending


@pytest.mark.asyncio
async def test_a_second_request_is_busy_and_the_first_is_unaffected() -> None:
    ex, _, _ = exchange()
    client = FakeClient()
    first = await started(ex, client)
    assert await ex.request(client.send, Peer()) == ArmOutcome(False, "busy")
    assert len(client.arms()) == 1 and ex.pending
    ex.deliver(result(client.arms()[0].id))
    assert await first == ArmOutcome(True, None)


@pytest.mark.asyncio
async def test_busy_while_a_disarm_is_in_flight() -> None:
    ex, sleeper, _ = exchange()
    client = FakeClient(mode="hang")
    task = await started(ex, client)
    sleeper.advance(ARM_RESULT_TIMEOUT_S)
    await task
    assert await ex.request(client.send, Peer()) == ArmOutcome(False, "busy")
    sleeper.advance(DISARM_SEND_TIMEOUT_S)
    await ex.drain()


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
    """Contract § 5: arm_result{armed}, solicited or not, opens no act path: Live stays unarmed (F036 wires it)."""
    import hc.session.session as session_module
    from guardrails.action_path_drivers import DRIVERS, play, ready, rig

    ex, _, _ = exchange()
    client = FakeClient()
    client.on_arm = lambda arm: ex.deliver(result(arm.id))
    assert await ex.request(client.send, Peer()) == ArmOutcome(True, None)
    ex.deliver(result("msg_0006armx"))
    r = rig(monkeypatch, DRIVERS["planner"][0], live=True, armed=False)
    assert r.session._dispatcher._armed is session_module._never
    issued: list[object] = []
    real_issue = r.session._dispatcher._tickets.issue
    monkeypatch.setattr(r.session._dispatcher._tickets, "issue", lambda *a, **k: issued.append(a) or real_issue(*a, **k))
    run = await play(r)
    assert ready(r.log) == [] and r.log.built == [] and issued == []
    assert "act" not in run.link.types()
