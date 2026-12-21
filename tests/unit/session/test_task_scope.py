"""F185 TaskScope (hc.session.task_scope; contract § 0.2, § 2.1, Rev 2 R8, Rev 2.1 M38/M39): one task's own
cancel. Synchronous, in a fixed order (halt, mute, confirmations, tasks, log), each step on its own; it never
touches the StopSwitch flag or its hooks; confirmations end `replaced`, never approved; B's cards are fresh.
"""

import asyncio
import json
from typing import Any

import pytest

from hc.app.progress import ProgressFeed
from hc.core.ids import AgentId
from hc.session.confirm import Approved, Cancelled, CancelReason, ConfirmQueue
from hc.session.stop import StopSwitch, run_tracked
from hc.session.task_scope import TaskScope
from unit.app.test_progress import record
from unit.session.support import HANG, FakeAsyncClock, ScriptedPrompter, request, settle

AGENT = AgentId("agt_cli")


class Spy:
    """A session, a feed and a queue that record into one shared list (the order check)."""

    def __init__(self, log: list[str], name: str, raises: bool = False) -> None:
        self.log, self.name, self.raises = log, name, raises
        self.replaced = False

    def mark_replaced(self) -> None:
        self.replaced = True

    def halt(self) -> None:
        self.log.append(f"halt:{self.name}")
        if self.raises:
            raise RuntimeError("boom")

    def mute(self) -> None:
        self.log.append(f"mute:{self.name}")
        if self.raises:
            raise RuntimeError("boom")

    def cancel_all(self, reason: CancelReason = CancelReason.STOPPED) -> list[Any]:
        self.log.append(f"confirm:{reason.value}")
        return []


class SpyTask:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    def done(self) -> bool:
        return False

    def cancel(self) -> bool:
        self.log.append("task")
        return True

    def add_done_callback(self, _: Any) -> None:
        return None


def scope_with_spies(log: list[str], *, raising: bool = False) -> TaskScope:
    scope = TaskScope(AGENT, err=lambda line: log.append(f"log:{line}"))
    scope.register(Spy(log, "a", raises=raising))  # type: ignore[arg-type]
    scope.register_feed(Spy(log, "feed", raises=raising))  # type: ignore[arg-type]
    scope.register_queue(Spy(log, "q"), lambda line: log.append(f"emit:{line}"))  # type: ignore[arg-type]
    scope.track(SpyTask(log))  # type: ignore[arg-type]
    return scope


def test_cancel_step_order() -> None:  # Rev 2.1 M38
    log: list[str] = []
    scope_with_spies(log).cancel()
    assert log == ["halt:a", "mute:feed", "confirm:replaced", "task", "log:hc: session: task replaced"]


def test_a_raising_step_still_runs_the_later_steps() -> None:
    log: list[str] = []
    scope_with_spies(log, raising=True).cancel()
    assert log == ["halt:a", "mute:feed", "confirm:replaced", "task", "log:hc: session: task replaced"]


def test_the_session_is_marked_replaced_before_it_halts() -> None:
    log: list[str] = []
    scope = TaskScope(AGENT, err=log.append)
    session = Spy(log, "a")
    scope.register(session)  # type: ignore[arg-type]
    scope.cancel()
    assert session.replaced and scope.cancelled


def test_a_second_cancel_is_a_no_op() -> None:
    log: list[str] = []
    scope = scope_with_spies(log)
    scope.cancel()
    log.clear()
    assert scope.cancel() == 0 and log == []


def test_registered_after_the_cancel_is_halted_at_once() -> None:
    log: list[str] = []
    scope = TaskScope(AGENT, err=lambda _: None)
    scope.cancel()
    scope.register(Spy(log, "late"))  # type: ignore[arg-type]
    scope.register_feed(Spy(log, "latefeed"))  # type: ignore[arg-type]
    scope.track(SpyTask(log))  # type: ignore[arg-type]
    assert log == ["halt:late", "mute:latefeed", "task"]


@pytest.mark.asyncio
async def test_scope_cancel_leaves_switch_and_hooks_alone() -> None:  # Rev 2.1 M39
    switch = StopSwitch()
    hooks: list[str] = []
    switch.add_stop_hook(lambda: hooks.append("disarm"))
    scope = TaskScope(AGENT, err=lambda _: None)
    scope.cancel()
    assert not switch.stopped and switch.source is None and hooks == []


@pytest.mark.asyncio
async def test_a_scope_cancel_is_the_stopped_outcome_never_a_cancelled_error() -> None:
    switch = StopSwitch()
    scope = TaskScope(AGENT, err=lambda _: None)

    async def turn() -> Any:
        await asyncio.Event().wait()

    running = asyncio.ensure_future(run_tracked(switch, AGENT, turn(), scope=scope))
    await settle()
    scope.cancel()
    outcome = await asyncio.wait_for(running, 2)
    assert outcome.code == 15 and scope.cancelled and not switch.stopped


@pytest.mark.asyncio
async def test_a_pending_confirm_is_cancelled_by_replace() -> None:  # step 3
    prompter = ScriptedPrompter([HANG])
    queue = ConfirmQueue(prompter, clock=FakeAsyncClock())
    lines: list[str] = []
    scope = TaskScope(AGENT, err=lambda _: None)
    scope.register_queue(queue, lines.append)
    pending = asyncio.ensure_future(queue.submit(request(1)))
    await settle()
    assert scope.cancel() >= 1
    answer = await asyncio.wait_for(pending, 2)
    assert answer == Cancelled(CancelReason.REPLACED) and not isinstance(answer, Approved)
    records = [json.loads(line) for line in lines if line.startswith("{")]
    assert [r["event"] for r in records] == ["cancelled_by_replace"]
    assert set(records[0]) == {"event", "kind", "agent", "app", "action_id", "decision_id", "turn", "tier"}
    assert any(line.startswith("cancelled_by_replace: ") for line in lines)


@pytest.mark.asyncio
async def test_b_gets_its_own_card() -> None:
    a_prompter = ScriptedPrompter([HANG])
    a_queue = ConfirmQueue(a_prompter, clock=FakeAsyncClock())
    scope = TaskScope(AGENT, err=lambda _: None)
    scope.register_queue(a_queue, lambda _: None)
    pending = asyncio.ensure_future(a_queue.submit(request(1)))
    await settle()
    scope.cancel()
    await asyncio.wait_for(pending, 2)
    b_prompter = ScriptedPrompter([b"y\n"])
    b_queue = ConfirmQueue(b_prompter, clock=FakeAsyncClock())
    TaskScope(AGENT, err=lambda _: None).register_queue(b_queue, lambda _: None)
    assert await asyncio.wait_for(b_queue.submit(request(2)), 2) == Approved(
        action_id="act_2", decision_id="dec_2"
    )
    assert len(b_prompter.shown) == 1 and a_prompter.shown and b_prompter.shown[0] != ""


def test_cancel_mutes_the_feed_keeps_counts() -> None:  # Rev 2 R8, M29
    sent: list[Any] = []
    feed = ProgressFeed("tsk_0000000000000001", sent.append)
    line = record()  # a planned tap
    feed(line)
    assert len(sent) == 1
    counts = (feed.counts.planned, feed.counts.shown)
    scope = TaskScope(AGENT, err=lambda _: None)
    scope.register_feed(feed)
    scope.cancel()
    feed(line)
    assert len(sent) == 1 and (feed.counts.planned, feed.counts.shown) == counts
