"""F185 AppTasks replacement (hc.cli.app_tasks; contract § 2.2, O5/O6, Rev 2 R6/R10/R11, Rev 2.1 R2.1-4): a
valid task while one runs cancels it at once (its scope) and waits as `next`; a queued one is replaced with
no round trip; refused texts never cancel; one result per id; the serve loop re-checks after dequeue; a
randomised schedule keeps at most one running task and never an act of a replaced task after its cancel
instant."""

import asyncio
import random
from dataclasses import dataclass, field
from typing import Any

import pytest

from hc.app import channel
from hc.cli.app_tasks import BUSY, REPLACED, AppTasks, TurnCtx
from hc.session.stop import StopSwitch, run_tracked
from unit.cli.test_app_tasks import FakeIO, outcomes, task

AGENT = "agt_cli"


def make() -> tuple[AppTasks, FakeIO, list[str], StopSwitch]:
    switch, io, err = StopSwitch(), FakeIO(), []
    return AppTasks(switch, io, err.append), io, err, switch


def text_task(n: int, text: str) -> channel.Task:
    return channel.Task(id=f"tsk_{n:016d}", text=text, app="com.apple.Notes")


@dataclass
class Rig:
    """The real serve loop with a fake turn body: each turn 'writes acts' to `wire` until its script ends."""

    tasks: AppTasks
    io: FakeIO
    switch: StopSwitch
    wire: list[tuple[str, int, int]] = field(default_factory=list)  # (event, task_seq, tick)
    tick: int = 0
    cancels: list[int] = field(default_factory=list)
    acks: list[int] = field(default_factory=list)
    running: int = 0
    most: int = 0
    ack_delay: float = 0.0
    act_delay: float = 0.001
    acts_per_turn: int = 3
    ack_ok: bool = True

    def stamp(self, event: str, seq: int) -> None:
        self.tick += 1
        self.wire.append((event, seq, self.tick))

    async def turn(self, ctx: TurnCtx) -> None:
        ctx.stage = "turn"

        async def work() -> Any:
            for _ in range(self.acts_per_turn):
                await asyncio.sleep(self.act_delay)
                if ctx.scope.cancelled:  # a halted session writes nothing (the real Session checks this)
                    break
                self.stamp("act", ctx.task_seq)
            from hc.session.observe_once import Outcome

            return Outcome(0)

        self.running += 1
        self.most = max(self.most, self.running)
        try:
            outcome = await run_tracked(self.switch, AGENT, work(), scope=ctx.scope)  # type: ignore[arg-type]
            ctx.code = outcome.code
        finally:
            ctx.turn_done()
            self.running -= 1

    async def handoff(self, seq: int, _start_ns: int, _unwound: Any) -> bool:
        self.stamp("cancel", seq)
        self.cancels.append(seq)
        await asyncio.sleep(self.ack_delay)
        if not self.ack_ok:
            self.switch.stop("replace_timeout")
            return False
        self.acks.append(seq)
        self.stamp("ack", seq)
        return not self.switch.stopped

    async def serve(self, quit: asyncio.Event) -> None:
        async def run(t: channel.Task) -> None:
            await self.tasks.run_body(t, lambda *_: None)

        await self.tasks.serve(quit, run, self.handoff)


def rig() -> Rig:
    tasks, io, _, switch = make()
    r = Rig(tasks, io, switch)
    tasks.turn = r.turn
    return r


# --- accept ------------------------------------------------------------------------------------------------


def test_a_queued_task_is_replaced_at_once_with_no_round_trip() -> None:
    tasks, io, err, _ = make()
    tasks.accept(task(1))
    tasks.accept(task(2))
    assert outcomes(io) == [(task(1).id, "stopped", "replaced")]
    assert tasks.current == task(2).id and tasks.queue.qsize() == 1 and tasks.queue.get_nowait() == task(2)
    assert BUSY not in err and tasks.pending_cancel is None


@pytest.mark.parametrize("text", ["   ", "\n\t", "x" * 2001, "\u0001\u0002"])
def test_bad_text_never_cancels(text: str) -> None:  # step 7, M10
    tasks, io, _, _ = make()
    tasks.accept(task(1))
    tasks.accept(text_task(2, text))
    assert outcomes(io) == [(text_task(2, text).id, "failed", "bad_task")]
    assert tasks.current == task(1).id and tasks.next is None


def test_mic_open_is_still_busy_and_never_cancels() -> None:
    tasks, io, err, _ = make()
    tasks.accept(task(1))
    tasks.accept(task(2), blocked=True)
    assert outcomes(io) == [(task(2).id, "failed", "busy")] and err == [BUSY] and tasks.current == task(1).id


@pytest.mark.asyncio
async def test_a_running_task_is_cancelled_at_the_accept_and_reported_replaced() -> None:
    r = rig()
    r.acts_per_turn, r.act_delay = 50, 0.01
    quit = asyncio.Event()
    serving = asyncio.ensure_future(r.serve(quit))
    r.tasks.accept(task(1))
    while not any(e == "act" for e, _, _ in r.wire):
        await asyncio.sleep(0.001)
    r.tasks.accept(task(2))
    cut = r.tick
    assert r.tasks.pending_cancel is not None and r.tasks.next == task(2)
    while r.tasks.current != task(2).id or r.tasks.next is not None:
        await asyncio.sleep(0.001)
    quit.set()
    await asyncio.wait_for(serving, 5)
    assert not [w for w in r.wire if w[0] == "act" and w[1] == 1 and w[2] > cut]  # I1
    assert (task(1).id, "stopped", "replaced") in outcomes(r.io)
    assert r.cancels == [1] and r.acks == [1]
    first_b = min(t for e, s, t in r.wire if e == "act" and s == 2)
    assert first_b > max(t for e, s, t in r.wire if e == "ack")  # O3: B acts only after the ack


@pytest.mark.asyncio
async def test_a_task_that_already_finished_keeps_its_outcome() -> None:  # Rev 2.1 R2.1-4, M32
    tasks, io, _, _ = make()
    release = asyncio.Event()

    async def turn(ctx: TurnCtx) -> None:
        ctx.stage, ctx.code = "turn", 0
        ctx.turn_done()  # run_one returned
        await release.wait()  # session.aclose() still running

    tasks.turn = turn
    cancels: list[int] = []

    async def handoff(seq: int, _: int, __: Any) -> bool:
        cancels.append(seq)
        return True

    quit = asyncio.Event()

    async def run(t: channel.Task) -> None:
        await tasks.run_body(t, lambda *_: None)

    serving = asyncio.ensure_future(tasks.serve(quit, run, handoff))
    tasks.accept(task(1))
    while not tasks.started:
        await asyncio.sleep(0.001)
    await asyncio.sleep(0.01)
    tasks.accept(task(2))
    assert tasks.pending_cancel is None and tasks.next == task(2)
    release.set()
    while not any(r.task == task(2).id for r in io.results):
        await asyncio.sleep(0.001)
    quit.set()
    await asyncio.wait_for(serving, 5)
    got = dict((r.task, (r.outcome, r.reason)) for r in io.results)
    assert got[task(1).id] == ("failed", "nothing_planned") and cancels == []
    assert [r.task for r in io.results].count(task(2).id) == 1


def test_a_third_submit_during_the_handoff_replaces_the_waiting_one() -> None:  # O6, M18
    tasks, io, _, _ = make()
    tasks.accept(task(1))
    tasks.started = True  # running
    tasks.accept(task(2))
    tasks.accept(task(3))
    assert (task(2).id, "stopped", "replaced") in outcomes(io) and tasks.next == task(3)
    assert REPLACED


def test_abandon_gives_next_its_stopped_result() -> None:  # Rev 2 R10, M31
    tasks, io, _, _ = make()
    tasks.accept(task(1))
    tasks.started = True
    tasks.accept(task(2))
    tasks.abandon()
    got = {r.task: (r.outcome, r.reason) for r in io.results}
    assert got[task(1).id] == ("stopped", "replaced") and got[task(2).id] == ("stopped", None)


@pytest.mark.asyncio
async def test_a_replaced_task_dequeued_but_not_started_never_runs() -> None:  # Rev 2 R6, M33
    tasks, io, _, _ = make()
    ran: list[str] = []

    async def turn(ctx: TurnCtx) -> None:
        ran.append(ctx.task.id)
        ctx.turn_done()

    tasks.turn = turn
    tasks.accept(task(1))
    dequeued = tasks.queue.get_nowait()  # the serve loop took it, but hasn't started it
    tasks.accept(task(2))  # replaces the "queued" one
    await tasks.run_body(dequeued, lambda *_: None)
    assert ran == [] and outcomes(io) == [(task(1).id, "stopped", "replaced")]


@pytest.mark.asyncio
async def test_stop_during_the_handoff_wins() -> None:  # O7, M17
    r = rig()
    r.acts_per_turn, r.act_delay, r.ack_delay = 50, 0.01, 0.2
    quit = asyncio.Event()
    serving = asyncio.ensure_future(r.serve(quit))
    r.tasks.accept(task(1))
    while not any(e == "act" for e, _, _ in r.wire):
        await asyncio.sleep(0.001)
    r.tasks.accept(task(2))
    while not r.cancels:
        await asyncio.sleep(0.001)
    r.switch.stop("button")
    await asyncio.wait_for(serving, 5)
    r.tasks.abandon()
    assert not [w for w in r.wire if w[1] == 2]
    assert {x.task: (x.outcome, x.reason) for x in r.io.results}[task(2).id] == ("stopped", None)


@pytest.mark.asyncio
async def test_a_failed_handoff_never_starts_b() -> None:  # I11/I16, M16/M28
    r = rig()
    r.acts_per_turn, r.act_delay, r.ack_ok = 50, 0.01, False
    quit = asyncio.Event()
    serving = asyncio.ensure_future(r.serve(quit))
    r.tasks.accept(task(1))
    while not any(e == "act" for e, _, _ in r.wire):
        await asyncio.sleep(0.001)
    r.tasks.accept(task(2))
    await asyncio.wait_for(serving, 5)
    assert r.switch.source == "replace_timeout" and not [w for w in r.wire if w[1] == 2]


@pytest.mark.asyncio
@pytest.mark.parametrize("seed", range(300))
async def test_random_schedules_keep_one_running_task(seed: int) -> None:  # step 4 invariant
    rnd = random.Random(seed)
    r = rig()
    r.acts_per_turn, r.act_delay, r.ack_delay = rnd.randint(1, 4), 0.0005, rnd.choice([0.0, 0.001, 0.003])
    quit = asyncio.Event()
    serving = asyncio.ensure_future(r.serve(quit))
    submitted: list[str] = []
    cut: dict[int, int] = {}
    stopped = False
    for n in range(1, rnd.randint(2, 7)):
        await asyncio.sleep(rnd.choice([0, 0, 0.0005, 0.002]))
        if rnd.random() < 0.05:
            r.switch.stop("button")
            stopped = True
            break
        running_seq = r.tasks.task_seq if r.tasks.started and r.tasks.current else None
        r.tasks.accept(task(n))
        submitted.append(task(n).id)
        if r.tasks.pending_cancel is not None and running_seq is not None:
            cut.setdefault(running_seq, r.tick)
    for _ in range(400):
        if stopped or (r.tasks.current is None and r.tasks.next is None):
            break
        await asyncio.sleep(0.002)
    quit.set()
    await asyncio.wait_for(serving, 5)
    r.tasks.abandon()
    assert r.most <= 1
    for seq, instant in cut.items():
        assert not [w for w in r.wire if w[0] == "act" and w[1] == seq and w[2] > instant]
    ids = [x.task for x in r.io.results]
    assert sorted(ids) == sorted(set(ids)) and set(ids) == set(submitted)
    seqs = [s for e, s, _ in r.wire if e == "act"]
    assert seqs == sorted(seqs)  # task_seq strictly grows across tasks
    if not stopped and submitted:
        last = {x.task: x for x in r.io.results}[submitted[-1]]
        assert last.reason != "replaced"


# --- security review L1: the hand-off is bounded from the cancel instant; the cancel goes out at once ---


def real_handoff(tasks: AppTasks, sent: list[int], limit_s: float) -> Any:
    """The real hand-off (hc.session.task_handoff) over a fake client that acks every task_cancel at once."""
    from hc.core.clock import FakeClock
    from hc.session import task_handoff
    from hc.wire.act import TaskCancelledBody
    from hc.wire.codec import TaskCancelled

    async def send(message: Any) -> None:
        sent.append(message.body.task_seq)
        body = TaskCancelledBody(task_seq=message.body.task_seq, released=0, failed=0, hold="none")
        tasks.acks.deliver(TaskCancelled(v=1, id="msg_0000ackl1x01", agent=message.agent, ts_ns=1,
                                         type="task_cancelled", body=body))  # fmt: skip

    async def handoff(seq: int, start_ns: int, unwound: Any) -> bool:
        return await task_handoff.handoff(send=send, acks=tasks.acks, agent=AGENT, seq=seq, start_ns=start_ns,
                                          clock=FakeClock(), timing=None, app=None, switch=tasks.switch,
                                          client_ok=True, limit_s=limit_s, unwound=unwound)  # fmt: skip

    return handoff


@pytest.mark.asyncio
@pytest.mark.timing
async def test_a_hung_aclose_after_the_cancel_stops_the_tree_within_the_bound() -> None:  # L1, M44
    tasks, _, _, switch = make()
    hang = asyncio.Event()
    ran: list[str] = []

    async def turn(ctx: TurnCtx) -> None:
        ran.append(ctx.task.id)
        ctx.stage = "turn"

        async def work() -> Any:
            await asyncio.Event().wait()

        await run_tracked(switch, AGENT, work(), scope=ctx.scope)  # type: ignore[arg-type]
        ctx.turn_done()
        await hang.wait()  # session.aclose() never returns

    tasks.turn = turn
    sent: list[int] = []
    quit = asyncio.Event()

    async def run(t: channel.Task) -> None:
        await tasks.run_body(t, lambda *_: None)

    serving = asyncio.ensure_future(tasks.serve(quit, run, real_handoff(tasks, sent, 0.2)))
    tasks.accept(task(1))
    for _ in range(2000):
        if ran:
            break
        await asyncio.sleep(0.001)
    tasks.accept(task(2))
    loop = asyncio.get_running_loop()
    start = loop.time()
    while not switch.stopped and loop.time() - start < 2.0:
        await asyncio.sleep(0.005)
    assert switch.source == "replace_timeout" and loop.time() - start < 1.0
    assert ran == [task(1).id] and sent == [1]  # the cancel went out; B never started
    hang.set()
    quit.set()
    await asyncio.wait_for(serving, 5)
    assert ran == [task(1).id]


@pytest.mark.asyncio
async def test_the_cancel_is_sent_at_the_cancel_instant() -> None:  # L1 (contract § 0.2 step 5)
    tasks, _, _, switch = make()
    release = asyncio.Event()
    ran: list[str] = []

    async def turn(ctx: TurnCtx) -> None:
        ran.append(ctx.task.id)
        ctx.stage = "turn"

        async def work() -> Any:
            await asyncio.Event().wait()

        await run_tracked(switch, AGENT, work(), scope=ctx.scope)  # type: ignore[arg-type]
        ctx.turn_done()
        await release.wait()  # A is still unwinding

    tasks.turn = turn
    sent: list[int] = []
    quit = asyncio.Event()

    async def run(t: channel.Task) -> None:
        await tasks.run_body(t, lambda *_: None)

    serving = asyncio.ensure_future(tasks.serve(quit, run, real_handoff(tasks, sent, 2.0)))
    tasks.accept(task(1))
    for _ in range(2000):
        if ran:
            break
        await asyncio.sleep(0.001)
    tasks.accept(task(2))
    for _ in range(50):
        await asyncio.sleep(0.001)
    assert sent == [1] and ran == [task(1).id]  # the fence goes up while A still unwinds; B waits
    release.set()
    for _ in range(2000):
        if len(ran) >= 2:
            break
        await asyncio.sleep(0.001)
    assert ran == [task(1).id, task(2).id] and not switch.stopped
    release.set()
    quit.set()
    await asyncio.wait_for(serving, 5)
