"""F185 security review L1 (hc.cli.app_tasks + hc.session.task_handoff): the hand-off starts at the cancel
instant and one REPLACE_ACK_S bound covers the client ack and the replaced task's whole unwind
(run_tracked, the cursor hide, `session.aclose()`, the pool); an overrun is the `replace_timeout` global
stop and the next task never starts."""

import asyncio
import contextlib
from typing import Any

import pytest

from hc.app import channel
from hc.cli.app_tasks import AppTasks, TurnCtx
from hc.session.stop import run_tracked
from unit.cli.test_app_tasks import task
from unit.cli.test_app_tasks_replace import AGENT, make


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
    serving.cancel()  # B's turn never ends on its own here
    with contextlib.suppress(asyncio.CancelledError):
        await serving
