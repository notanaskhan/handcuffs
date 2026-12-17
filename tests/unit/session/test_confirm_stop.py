"""F043: stop, cancellation and decline handling in ConfirmQueue (docs/sprints/F043.md rev 2, item 7)."""

import asyncio

import pytest

from hc.session.confirm import TIMEOUT_S, Approved, Cancelled, CancelReason, ConfirmQueue, TurnOutcome
from unit.session.support import HANG, FakeAsyncClock, ScriptedPrompter, request, settle

pytestmark = pytest.mark.asyncio
STOPPED = Cancelled(CancelReason.STOPPED)


async def test_cancel_all_cancels_the_active_and_queued_requests() -> None:
    clock = FakeAsyncClock()
    prompter = ScriptedPrompter([HANG, b"y\n"])
    queue = ConfirmQueue(prompter, clock=clock)
    a = asyncio.create_task(queue.submit(request(1)))
    b = asyncio.create_task(queue.submit(request(2, agent_id="agt_bob", agent="Bob")))
    await settle()
    queue.cancel_all()
    assert await asyncio.wait_for(a, 2) == STOPPED and await asyncio.wait_for(b, 2) == STOPPED
    assert a.result().turn_outcome is TurnOutcome.STOPPED
    await settle()
    assert prompter.cancelled == 1 and prompter.active == 0 and len(prompter.shown) == 1
    assert clock.sleepers == 0
    assert any("stopped" in n for n in prompter.notices)
    assert queue.idle


async def test_submit_after_stop_is_cancelled_at_once_until_reset() -> None:
    prompter = ScriptedPrompter([b"y\n"])
    queue = ConfirmQueue(prompter, clock=FakeAsyncClock())
    queue.cancel_all()
    assert await asyncio.wait_for(queue.submit(request(1)), 2) == STOPPED
    assert prompter.shown == []
    queue.reset()
    assert await asyncio.wait_for(queue.submit(request(2)), 2) == Approved(
        action_id="act_2", decision_id="dec_2"
    )


async def test_cancelling_a_queued_submit_removes_it_and_it_is_never_prompted() -> None:
    loop = asyncio.get_running_loop()
    first: asyncio.Future[bytes] = loop.create_future()
    prompter = ScriptedPrompter([first, b"y\n"])
    queue = ConfirmQueue(prompter, clock=FakeAsyncClock())
    a = asyncio.create_task(queue.submit(request(1)))
    b = asyncio.create_task(queue.submit(request(2, agent_id="agt_bob", agent="Bob")))
    c = asyncio.create_task(queue.submit(request(3, agent_id="agt_cy", agent="Cy")))
    await settle()
    b.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(b, 2)
    first.set_result(b"y\n")
    assert isinstance(await asyncio.wait_for(a, 2), Approved)
    assert await asyncio.wait_for(c, 2) == Approved(action_id="act_3", decision_id="dec_3")
    assert len(prompter.shown) == 2 and not any("Bob" in s for s in prompter.shown)


async def test_cancelling_the_active_submit_propagates_and_cancels_the_reader() -> None:
    clock = FakeAsyncClock()
    prompter = ScriptedPrompter([HANG, b"y\n"])
    queue = ConfirmQueue(prompter, clock=clock)
    a = asyncio.create_task(queue.submit(request(1)))
    b = asyncio.create_task(queue.submit(request(2, agent_id="agt_bob", agent="Bob")))
    await settle()
    a.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(a, 2)
    assert isinstance(await asyncio.wait_for(b, 2), Approved)
    assert prompter.cancelled == 1 and prompter.active == 0 and clock.sleepers == 0


async def test_cancelled_error_reaches_the_submitter_during_stop() -> None:
    prompter = ScriptedPrompter([HANG])
    queue = ConfirmQueue(prompter, clock=FakeAsyncClock())

    async def turn() -> None:
        await asyncio.wait_for(queue.submit(request(1)), 2)
        await asyncio.get_running_loop().create_future()  # never reached in this test

    task = asyncio.create_task(turn())
    await settle()
    queue.cancel_all()
    task.cancel()  # the stop path also cancels the agent's turn task
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 2)
    await settle()
    assert prompter.active == 0 and queue.idle


async def test_decline_drops_that_agents_other_requests_from_the_same_turn() -> None:
    prompter = ScriptedPrompter([b"n\n", b"y\n", b"y\n"])
    queue = ConfirmQueue(prompter, clock=FakeAsyncClock())
    a = asyncio.create_task(queue.submit(request(1, turn="trn_1")))
    same = asyncio.create_task(queue.submit(request(2, turn="trn_1")))
    other_agent = asyncio.create_task(queue.submit(request(3, agent_id="agt_bob", agent="Bob", turn="trn_1")))
    next_turn = asyncio.create_task(queue.submit(request(4, turn="trn_2")))
    assert await asyncio.wait_for(a, 2) == Cancelled(CancelReason.DECLINED)
    assert await asyncio.wait_for(same, 2) == Cancelled(CancelReason.DECLINED)
    assert isinstance(await asyncio.wait_for(other_agent, 2), Approved)
    assert isinstance(await asyncio.wait_for(next_turn, 2), Approved)
    assert len(prompter.shown) == 3
    # A later request from the declined turn is refused at once too.
    assert await asyncio.wait_for(queue.submit(request(5, turn="trn_1")), 2) == Cancelled(
        CancelReason.DECLINED
    )
    assert len(prompter.shown) == 3


async def test_timeout_also_drops_the_rest_of_that_turn() -> None:
    clock = FakeAsyncClock()
    prompter = ScriptedPrompter([HANG, b"y\n"])
    queue = ConfirmQueue(prompter, clock=clock)
    a = asyncio.create_task(queue.submit(request(1)))
    b = asyncio.create_task(queue.submit(request(2)))
    await settle()
    clock.advance(TIMEOUT_S)
    assert await asyncio.wait_for(a, 2) == Cancelled(CancelReason.TIMEOUT)
    assert await asyncio.wait_for(b, 2) == Cancelled(CancelReason.TIMEOUT)
    assert len(prompter.shown) == 1


async def test_reset_is_only_called_from_the_stop_or_session_path() -> None:
    from pathlib import Path

    import hc.session.confirm as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    assert source.count("reset(") == 1  # the definition only: submit/answer paths never re-open the queue


async def test_cancelling_the_worker_from_outside_ends_every_submit_as_stopped() -> None:
    prompter = ScriptedPrompter([HANG, b"y\n"])
    queue = ConfirmQueue(prompter, clock=FakeAsyncClock())
    a = asyncio.create_task(queue.submit(request(1)))
    b = asyncio.create_task(queue.submit(request(2, agent_id="agt_bob", agent="Bob")))
    await settle()
    worker = queue._worker
    assert worker is not None
    worker.cancel()
    assert await asyncio.wait_for(a, 2) == STOPPED
    assert await asyncio.wait_for(b, 2) == STOPPED
    assert prompter.active == 0 and len(prompter.shown) == 1
