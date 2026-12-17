"""F136: ArmExchange, the brain half of the arm handshake (docs/sprints/F136.md and its Rev 2).

Fail closed: armed only for a matching `arm_result{armed}` within one 1 s deadline (measured from before the
send) with no stop; everything else is refused. Precedence: stopped > the client's reason > timeout. Fake
sleep only: nothing here waits on real time.
"""

import asyncio

import pytest

from hc.session.arming import ARM_RESULT_TIMEOUT_S, DISARM_SEND_TIMEOUT_S, ArmOutcome
from hc.wire.codec import dump, parse
from unit.session.arming_support import FakeClient, Peer, exchange, result, started
from unit.session.support import settle

pytestmark = pytest.mark.usefixtures("no_lost_tasks")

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
@pytest.mark.parametrize(
    "reason", ["stop_tap_unhealthy", "secure_input", "stopped", "not_trusted", "unavailable"]
)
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
@pytest.mark.parametrize(
    "peer", [Peer(minor=0), Peer(types=frozenset({"hello"}))], ids=["v1.0", "no-arm_result"]
)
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
    ex, sleeper, _ = exchange()
    client = FakeClient(mode="raise")
    assert await ex.request(client.send, Peer()) == ArmOutcome(False, "send_failed")
    assert not ex.pending
    await settle()
    sleeper.advance(DISARM_SEND_TIMEOUT_S)
    await ex.drain()  # F036: a failed send owes a disarm (test_arming_errors.py)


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
    await settle()  # the disarm task starts its bounded send
    assert client.disarms() == ["error"]
    sleeper.advance(DISARM_SEND_TIMEOUT_S)
    await ex.drain()
    second = await started(ex, client)  # no disarm in flight any more: a new request goes out
    assert len(client.arms()) == 2
    second.cancel()
    with pytest.raises(asyncio.CancelledError):
        await second
    await settle()
    sleeper.advance(DISARM_SEND_TIMEOUT_S)
    await ex.drain()
