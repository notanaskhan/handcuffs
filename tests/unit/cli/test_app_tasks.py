"""F180 AppTasks (hc.cli.app_tasks; contract § 1.3, Rev 2 R2/R6): one result per accepted id; busy gets an
immediate result and leaves the current task alone; duplicate ids are dropped with a fixed line and no
result (M34); a queued task that never started gets `stopped` (M31)."""

from typing import Any

from hc.app import channel
from hc.app.progress import Counts
from hc.cli.app_tasks import BUSY, DUPLICATE, SEEN_MAX, AppTasks
from hc.session.stop import StopSwitch


class FakeIO:
    def __init__(self) -> None:
        self.results: list[Any] = []

    def send_result(self, result: Any) -> None:
        self.results.append(result)

    def send_progress(self, progress: Any) -> None:
        raise AssertionError("no progress here")


def task(n: int) -> channel.Task:
    return channel.Task(id=f"tsk_{n:016d}", text="hi", app="com.apple.Notes")


def make() -> tuple[AppTasks, FakeIO, list[str], StopSwitch]:
    switch, io, err = StopSwitch(), FakeIO(), []
    return AppTasks(switch, io, err.append), io, err, switch


def outcomes(io: FakeIO) -> list[tuple[str, str, str | None]]:
    return [(r.task, r.outcome, r.reason) for r in io.results]


def test_accept_queues_one() -> None:
    tasks, io, err, _ = make()
    tasks.accept(task(1))
    assert tasks.current == task(1).id and tasks.queue.qsize() == 1 and io.results == [] and err == []


def test_busy_gets_an_immediate_result_and_the_current_task_stays() -> None:
    # F185: a second task now replaces (test_app_tasks_replace.py); `busy` is left for the open mic (F102 L2)
    tasks, io, err, _ = make()
    tasks.accept(task(1))
    tasks.accept(task(2), blocked=True)
    assert outcomes(io) == [(task(2).id, "failed", "busy")] and err == [BUSY]
    assert tasks.current == task(1).id and tasks.queue.qsize() == 1


def test_duplicate_running_id_is_dropped_without_a_result() -> None:  # M34
    tasks, io, err, _ = make()
    tasks.accept(task(1))
    tasks.accept(task(1))
    assert io.results == [] and err == [DUPLICATE] and tasks.current == task(1).id


def test_duplicate_finished_id_is_dropped_without_a_result() -> None:
    tasks, io, err, _ = make()
    tasks.accept(task(1))
    tasks.queue.get_nowait()
    tasks.started = True
    tasks.finish("turn", 0, Counts(planned=1))
    tasks.accept(task(1))
    assert outcomes(io) == [(task(1).id, "done", None)] and err == [DUPLICATE] and tasks.current is None


def test_seen_ids_are_bounded() -> None:
    tasks, _, _, _ = make()
    for n in range(SEEN_MAX + 1):
        tasks.accept(task(n))
        tasks.queue.get_nowait()
        tasks.finish("turn", 0, Counts())
    tasks.accept(task(0))  # forgotten after SEEN_MAX more: accepted again
    assert tasks.current == task(0).id


def test_finish_is_once() -> None:
    tasks, io, _, _ = make()
    tasks.accept(task(1))
    tasks.finish("turn", 0, Counts(planned=1))
    tasks.finish("turn", 0, Counts(planned=1))
    tasks.abandon()
    assert len(io.results) == 1


def test_queued_then_stop() -> None:  # M31
    tasks, io, _, switch = make()
    tasks.accept(task(1))
    switch.stop("button")
    tasks.abandon()
    assert outcomes(io) == [(task(1).id, "stopped", None)]


def test_queued_then_bye_or_bad_line() -> None:
    tasks, io, _, switch = make()
    tasks.accept(task(1))
    switch.stop("signal")
    tasks.abandon()
    assert outcomes(io) == [(task(1).id, "stopped", None)]


def test_running_then_peer_lost_is_client_lost() -> None:
    tasks, io, _, switch = make()
    tasks.accept(task(1))
    tasks.started = True
    switch.stop("peer_lost")
    tasks.abandon()
    assert outcomes(io) == [(task(1).id, "failed", "client_lost")]


def test_abandon_without_a_task_sends_nothing() -> None:
    tasks, io, _, _ = make()
    tasks.abandon()
    assert io.results == []


def test_results_carry_the_agent_id() -> None:
    tasks, io, _, _ = make()
    tasks.accept(task(1))
    tasks.finish("turn", 0, Counts(planned=2, denied=1))
    assert io.results[0].agent == "agt_cli" and (io.results[0].planned, io.results[0].denied) == (2, 1)
