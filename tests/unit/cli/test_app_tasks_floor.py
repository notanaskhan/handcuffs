"""F120 (contract § 0.6, T8; F185 security review L2, REQUIRED before Live app trees; mutant M8): one GenFloor
for the tree's life. Every task's TurnCtx gets the same floor, so a late observation of a finished or replaced
task (a gen at or below what an earlier task took) never answers the next task's request."""

from typing import Any

import pytest

from hc.app import channel
from hc.cli.app_tasks import AppTasks
from hc.session.observe_once import GenFloor
from hc.session.stop import StopSwitch


class FakeIO:
    def send_result(self, result: Any) -> None:
        return None

    def send_progress(self, progress: Any) -> None:
        return None


def task(n: int) -> channel.Task:
    return channel.Task(id=f"tsk_{n:016d}", text="hi", app="com.apple.Notes")


@pytest.mark.asyncio
async def test_every_task_gets_the_trees_one_floor() -> None:
    tasks = AppTasks(StopSwitch(), FakeIO(), lambda _: None)
    floors: list[GenFloor] = []

    async def turn(ctx: Any) -> None:
        floors.append(ctx.floor)
        ctx.floor.accept(40 + len(floors))  # this task's observation

    tasks.turn = turn
    for n in (1, 2, 3):
        tasks.accept(task(n))
        queued = tasks.queue.get_nowait()
        await tasks.run_body(queued, lambda *a: None)
    assert len(floors) == 3 and floors[0] is floors[1] is floors[2] is tasks.floor
    assert not tasks.floor.accept(41)  # task 1's late observation is never taken by a later task
    assert tasks.floor.accept(44)


def test_the_floor_exists_before_any_task() -> None:
    tasks = AppTasks(StopSwitch(), FakeIO(), lambda _: None)
    assert isinstance(tasks.floor, GenFloor) and tasks.floor.floor == -1
