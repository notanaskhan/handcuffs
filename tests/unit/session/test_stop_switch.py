"""F034: the StopSwitch (one synchronous stop path) and run_tracked (switch cancel vs caller cancel)."""

import asyncio
import json
from typing import Any

import pytest

from hc.core.ids import AgentId
from hc.session import observe_text
from hc.session import run_text as text
from hc.session.confirm import Cancelled, CancelReason, ConfirmQueue
from hc.session.observe_once import Outcome
from hc.session.stop import StopReport, StopSwitch, run_tracked, stopped_outcome
from unit.session.run_support import Spans, new_session
from unit.session.support import HANG, ScriptedPrompter, heads_up, request, settle

CANARY = "CANARY-stop-label-91c2"
pytestmark = pytest.mark.usefixtures("no_lost_tasks")


async def hang() -> Outcome:
    await asyncio.Event().wait()
    return Outcome(0)


@pytest.mark.asyncio
async def test_stop_cancels_tracked_tasks_and_is_idempotent() -> None:
    switch = StopSwitch()
    a, b = asyncio.ensure_future(hang()), asyncio.ensure_future(hang())
    switch.track(AgentId("agt_a"), a)
    switch.track(AgentId("agt_b"), b)
    assert not switch.stopped and switch.source is None
    report = switch.stop("button")
    assert report == StopReport(2, first=True)
    assert switch.stopped and switch.is_stopped() and switch.source == "button"
    assert switch.stop("gesture") == StopReport(0, first=False)  # a repeat is a no-op
    assert switch.source == "button"
    assert not hasattr(switch, "epoch")  # security review LOW (e): the unused epoch is gone
    await switch.drained()
    assert a.cancelled() and b.cancelled()


@pytest.mark.asyncio
async def test_done_tasks_are_not_counted_and_tracking_after_the_stop_cancels_at_once() -> None:
    switch = StopSwitch()
    done = asyncio.ensure_future(asyncio.sleep(0))
    switch.track(AgentId("agt_a"), done)
    await done
    assert switch.stop("gesture").cancelled == 0
    late = asyncio.ensure_future(hang())
    switch.track(AgentId("agt_a"), late)
    await asyncio.wait({late})
    assert late.cancelled()


@pytest.mark.asyncio
async def test_unknown_source_still_stops() -> None:
    switch = StopSwitch()
    assert switch.stop("bogus").first and switch.stopped and switch.source == "signal"


@pytest.mark.asyncio
async def test_pending_confirmations_are_cancelled_and_logged_as_cancelled_by_stop() -> None:
    """Test step 2: the active must prompt and a queued heads-up are both cancelled and logged (ids only)."""
    prompter = ScriptedPrompter([HANG, HANG])
    queue = ConfirmQueue(prompter)
    switch = StopSwitch()
    log: list[str] = []
    switch.register_queue(queue, log.append)
    first = asyncio.ensure_future(queue.submit(request(1, label=CANARY, text=CANARY)))
    second = asyncio.ensure_future(queue.submit(heads_up(2, label=CANARY)))
    await settle()
    assert prompter.active == 1
    report = switch.stop("gesture")
    assert report.cancelled == 2
    assert await first == Cancelled(CancelReason.STOPPED)
    assert await second == Cancelled(CancelReason.STOPPED)
    records = [json.loads(line) for line in log if line.startswith("{")]
    assert [(r["event"], r["action_id"], r["tier"]) for r in records] == [
        ("cancelled_by_stop", "act_1", "must"), ("cancelled_by_stop", "act_2", "heads_up")
    ]  # fmt: skip
    assert all((r["agent"], r["app"]) == ("agt_ada", "com.apple.TextEdit") for r in records)
    humans = [line for line in log if not line.startswith("{")]
    assert len(humans) == 2 and all(line.startswith("cancelled_by_stop: [Ada · TextEdit]") for line in humans)
    assert CANARY not in "\n".join(log)
    assert await queue.submit(request(3)) == Cancelled(CancelReason.STOPPED)
    await settle()
    assert prompter.active == 0


@pytest.mark.asyncio
async def test_a_queue_registered_after_the_stop_is_cancelled_at_once() -> None:
    switch = StopSwitch()
    switch.stop("button")
    queue = ConfirmQueue(ScriptedPrompter([]))
    switch.register_queue(queue, lambda _: None)
    assert await queue.submit(request(1)) == Cancelled(CancelReason.STOPPED)


@pytest.mark.asyncio
async def test_a_raising_logger_still_cancels_everything_and_returns_the_report() -> None:
    queue = ConfirmQueue(ScriptedPrompter([HANG]))
    switch = StopSwitch()
    session = new_session()
    switch.register(session)

    def broken(_: str) -> None:
        raise RuntimeError("log down")

    switch.register_queue(queue, broken)
    pending = asyncio.ensure_future(queue.submit(request(1)))
    task = asyncio.ensure_future(hang())
    switch.track(AgentId("agt_a"), task)
    await settle()
    report = switch.stop("gesture")
    assert report == StopReport(2, first=True)
    assert session.stopped
    assert await pending == Cancelled(CancelReason.STOPPED)
    await asyncio.wait({task})
    assert task.cancelled()


@pytest.mark.asyncio
async def test_a_failing_halt_or_queue_never_keeps_the_others_running() -> None:
    class Broken:
        agent = new_session().agent
        target = new_session().target

        def halt(self) -> None:
            raise RuntimeError("no")

    class BadQueue:
        def cancel_all(self, reason: Any) -> list[Any]:
            raise RuntimeError("no")

    switch = StopSwitch()
    switch.register(Broken())  # type: ignore[arg-type]
    good = new_session()
    switch.register(good)
    switch.register_queue(BadQueue(), lambda _: None)  # type: ignore[arg-type]
    task = asyncio.ensure_future(hang())
    switch.track(AgentId("agt_a"), task)
    assert switch.stop("button").cancelled == 1
    assert good.stopped
    await asyncio.wait({task})
    assert task.cancelled()


@pytest.mark.asyncio
async def test_spans_one_per_agent_with_app_and_never_raise() -> None:
    switch = StopSwitch()
    a = new_session()
    switch.register(a)
    spans = Spans()
    switch.record_spans(spans, 0.0)
    assert spans.rows == [{"agent": a.agent.id, "span": "stop", "ms": 0.0, "app": "com.apple.Notes",
                           "outcome": "stopped"}]  # fmt: skip

    class Broken:
        def span(self, **_: Any) -> None:
            raise ValueError("bad")

    switch.record_spans(Broken(), 1.0)  # type: ignore[arg-type]
    switch.record_spans(None, 1.0)


@pytest.mark.asyncio
async def test_stopped_outcome_keeps_the_lost_session_outcome_for_a_lost_client() -> None:
    lost = stopped_outcome("peer_lost")
    assert (lost.code, lost.stderr, lost.lost) == (6, observe_text.DISCONNECTED, True)
    for source in ("gesture", "button", "permission_lost", "signal", None):
        got = stopped_outcome(source)
        assert (got.code, got.stderr, got.lost) == (text.EXIT_STOPPED, text.STOPPED, False)
    assert text.EXIT_STOPPED == 15


@pytest.mark.asyncio
async def test_run_tracked_maps_a_switch_cancel_to_the_stopped_outcome() -> None:
    switch = StopSwitch()
    started = asyncio.Event()

    async def work() -> Outcome:
        started.set()
        await asyncio.Event().wait()
        return Outcome(0)

    runner = asyncio.ensure_future(run_tracked(switch, AgentId("agt_a"), work()))
    await started.wait()
    switch.stop("gesture")
    got = await runner
    assert (got.code, got.stderr) == (15, text.STOPPED)


@pytest.mark.asyncio
async def test_run_tracked_returns_the_work_result_and_propagates_a_caller_cancel() -> None:
    switch = StopSwitch()

    async def ok() -> Outcome:
        return Outcome(0, stdout="done")

    assert (await run_tracked(switch, AgentId("agt_a"), ok())).stdout == "done"
    started = asyncio.Event()
    inner: list[asyncio.Task[Any]] = []

    async def work() -> Outcome:
        current = asyncio.current_task()
        assert current is not None
        inner.append(current)
        started.set()
        await asyncio.Event().wait()
        return Outcome(0)

    runner = asyncio.ensure_future(run_tracked(switch, AgentId("agt_a"), work()))
    await started.wait()
    runner.cancel()  # a signal: the caller is cancelled, not the switch
    with pytest.raises(asyncio.CancelledError):
        await runner
    assert inner[0].cancelled()


@pytest.mark.asyncio
async def test_run_tracked_with_a_signal_racing_a_wire_stop_still_propagates_the_cancel() -> None:
    """Both land before run_tracked resumes: the caller's cancel (exit 130) wins over the stop (15)."""
    switch = StopSwitch()
    started = asyncio.Event()

    async def work() -> Outcome:
        started.set()
        await asyncio.Event().wait()
        return Outcome(0)

    runner = asyncio.ensure_future(run_tracked(switch, AgentId("agt_a"), work()))
    await started.wait()
    switch.stop("gesture")
    runner.cancel()
    with pytest.raises(asyncio.CancelledError):
        await runner


@pytest.mark.asyncio
async def test_run_tracked_reraises_a_foreign_cancel_of_the_work() -> None:
    switch = StopSwitch()
    started = asyncio.Event()
    inner: list[asyncio.Task[Any]] = []

    async def work() -> Outcome:
        current = asyncio.current_task()
        assert current is not None
        inner.append(current)
        started.set()
        await asyncio.Event().wait()
        return Outcome(0)

    runner = asyncio.ensure_future(run_tracked(switch, AgentId("agt_a"), work()))
    await started.wait()
    inner[0].cancel()  # not the switch: not a stop
    with pytest.raises(asyncio.CancelledError):
        await runner


@pytest.mark.asyncio
async def test_drained_is_bounded_and_keeps_a_strong_reference() -> None:
    switch = StopSwitch(unwind_s=0.05)
    release = asyncio.Event()

    async def slow_unwind() -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await release.wait()  # unwinding takes longer than the drain bound
            raise

    task = asyncio.ensure_future(slow_unwind())
    switch.track(AgentId("agt_a"), task)
    await settle(2)
    switch.stop("gesture")
    assert switch._unwinding is not None  # held by the switch, never only by the loop
    await asyncio.wait_for(switch.drained(), 2)
    assert not task.done()
    release.set()
    await asyncio.wait({task})
    assert task.cancelled()
