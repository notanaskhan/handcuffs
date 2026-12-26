"""task-stream (hc.cli.app_follow; app channel 1.12): a task that `follows` the current one joins it (no
cancel, no replace); its id shares the current task's result, sent just before it; speech nobody took, or
that came just after the end, starts a new task carrying the previous one; replaced tasks' follow-ups are
stopped."""

import asyncio
from typing import Any

import pytest

from hc.app import channel
from hc.cli.app_tasks import AppTasks, TurnCtx
from hc.session.follow_ups import CARRY_WINDOW_NS
from hc.session.stop import StopSwitch
from unit.cli.test_app_tasks import FakeIO, outcomes

FIRST = "tsk_0000000000000001"
SECOND = "tsk_0000000000000002"
THIRD = "tsk_0000000000000003"


def say(task_id: str, text: str, follows: str | None = None) -> channel.Task:
    return channel.Task(id=task_id, text=text, app="com.apple.Safari", follows=follows)


class Turns:
    """A fake turn body: each run waits for `go`, records its text, and takes follow-ups when `takes`."""

    def __init__(self, tasks: AppTasks, takes: bool = True) -> None:
        self.tasks, self.takes = tasks, takes
        self.go = asyncio.Event()
        self.ran: list[tuple[str, str]] = []
        self.taken: list[str] = []
        tasks.turn = self.turn

    async def turn(self, ctx: TurnCtx) -> None:
        ctx.stage = "turn"
        self.ran.append((ctx.task.id, ctx.task.text))
        await self.go.wait()
        if self.takes and ctx.follow_ups is not None:
            self.taken.extend(ctx.follow_ups.take())
            ctx.follow_ups.summary = "Safari is open."
        ctx.code = 0
        ctx.turn_done()


def make(now: list[int] | None = None) -> tuple[AppTasks, FakeIO]:
    clock = now if now is not None else [0]
    io = FakeIO()
    return AppTasks(StopSwitch(), io, [].append, now_ns=lambda: clock[0]), io


async def serve(tasks: AppTasks) -> tuple[asyncio.Event, asyncio.Task[None]]:
    quit = asyncio.Event()

    async def run(t: channel.Task) -> None:
        await tasks.run_body(t, lambda *_: None)

    async def handoff(*_: Any) -> bool:
        return True

    loop = asyncio.ensure_future(tasks.serve(quit, run, handoff))
    await asyncio.sleep(0)
    return quit, loop


async def settle(turns: Turns, tasks: AppTasks, quit: asyncio.Event, loop: asyncio.Task[None]) -> None:
    turns.go.set()
    for _ in range(50):
        await asyncio.sleep(0)
        if tasks.current is None and tasks.next is None:
            break
    quit.set()
    await asyncio.wait_for(loop, 2)


@pytest.mark.asyncio
async def test_a_follow_up_joins_the_running_task_and_shares_its_result() -> None:
    tasks, io = make()
    turns = Turns(tasks)
    quit, loop = await serve(tasks)
    tasks.accept(say(FIRST, "open Safari"))
    await asyncio.sleep(0)
    tasks.accept(say(SECOND, "then search for cats", follows=FIRST))
    assert tasks.current == FIRST and tasks.next is None and io.results == []  # nothing cancelled or replaced
    await settle(turns, tasks, quit, loop)
    assert turns.taken == ["then search for cats"] and [r[0] for r in turns.ran] == [FIRST]
    # the follow-up's result first, the same as its task's (no steps here: nothing_planned)
    got = outcomes(io)
    assert [r[0] for r in got] == [SECOND, FIRST] and got[0][1:] == got[1][1:]


@pytest.mark.asyncio
async def test_a_follow_up_nobody_took_starts_next_carrying_the_task() -> None:
    tasks, io = make()
    turns = Turns(tasks, takes=False)  # the line-grammar path never takes follow-ups
    quit, loop = await serve(tasks)
    tasks.accept(say(FIRST, "open Safari"))
    await asyncio.sleep(0)
    tasks.accept(say(SECOND, "then search for cats", follows=FIRST))
    await settle(turns, tasks, quit, loop)
    carried = "then search for cats\n\nPrevious task: open Safari"
    assert turns.ran == [(FIRST, "open Safari"), (SECOND, carried)]
    assert [r[0] for r in outcomes(io)] == [FIRST, SECOND]


@pytest.mark.asyncio
async def test_a_follow_up_just_after_the_end_carries_the_summary_and_a_late_one_does_not() -> None:
    now = [0]
    tasks, io = make(now)
    turns = Turns(tasks)
    quit, loop = await serve(tasks)
    tasks.accept(say(FIRST, "open Safari"))
    turns.go.set()
    for _ in range(20):
        await asyncio.sleep(0)
    assert [r[0] for r in outcomes(io)] == [FIRST]
    now[0] = CARRY_WINDOW_NS  # still inside the window
    tasks.accept(say(SECOND, "search for cats in it", follows=FIRST))
    for _ in range(20):
        await asyncio.sleep(0)
    carried = "search for cats in it\n\nPrevious task: open Safari (it ended: Safari is open.)"
    assert turns.ran[1] == (SECOND, carried)
    now[0] = 3 * CARRY_WINDOW_NS
    tasks.accept(say(THIRD, "and play music", follows=SECOND))
    await settle(turns, tasks, quit, loop)
    assert turns.ran[2] == (THIRD, "and play music")


def test_a_follow_up_of_the_waiting_task_joins_its_text_and_its_result() -> None:
    tasks, io = make()
    tasks.accept(say(FIRST, "open Safari"))
    tasks.started = True  # running: a new task waits as next
    tasks.accept(say(SECOND, "open Notes"))
    tasks.accept(say(THIRD, "and make a note", follows=SECOND))
    assert tasks.next is not None and tasks.next.text == "open Notes\nThe user added: and make a note"
    tasks.abandon()
    assert outcomes(io)[-2:] == [(THIRD, "stopped", None), (SECOND, "stopped", None)]


def test_a_replaced_tasks_follow_ups_are_stopped_with_it() -> None:
    tasks, io = make()
    tasks.accept(say(FIRST, "open Safari"))  # queued, not started
    tasks.accept(say(SECOND, "and go to apple.com", follows=FIRST))
    tasks.accept(say(THIRD, "Housefly open Notes"))  # a new request replaces the queued task
    assert outcomes(io) == [(SECOND, "stopped", "replaced"), (FIRST, "stopped", "replaced")]
    assert tasks.current == THIRD


def test_unrunnable_follow_up_text_never_joins() -> None:
    tasks, io = make()
    tasks.accept(say(FIRST, "open Safari"))
    tasks.started = True
    tasks.accept(say(SECOND, "​", follows=FIRST))
    assert outcomes(io) == [(SECOND, "failed", "bad_task")] and tasks.follow.current is not None
    assert not tasks.follow.current.pending


@pytest.mark.asyncio
async def test_instead_replaces_the_running_task_carrying_it() -> None:
    """Release 2 item 3 (general agent § 6): follow-ups join, "instead" replaces."""
    tasks, io = make()
    turns = Turns(tasks)
    quit, loop = await serve(tasks)
    tasks.accept(say(FIRST, "find flights to Paris"))
    for _ in range(20):
        if turns.ran:
            break
        await asyncio.sleep(0)
    tasks.accept(say(SECOND, "to Rome instead", follows=FIRST))
    assert tasks.next is not None and tasks.next.id == SECOND and tasks.next.follows is None
    assert tasks.next.text == "to Rome instead\n\nPrevious task: find flights to Paris"
    await settle(turns, tasks, quit, loop)
    assert [r[0] for r in turns.ran] == [FIRST, SECOND] and turns.taken == []
    got = {r[0]: r[1] for r in outcomes(io)}
    assert got[FIRST] == "stopped"
