"""The client round trip of a task replacement (F185, ADR 0051; docs/sprints/F185.md § 0.3, § 2.2, § 2.4, Rev
2 R1).

After a replaced task's run has returned (its turn unwound, its result sent), `handoff` writes the one
`task_cancel{task_seq}` (agent-scoped, no text: the only place one is built, guardrail G-R2) and waits for
the client's matching `task_cancelled`, at most REPLACE_ACK_S from the cancel instant. The next task starts
only on a clean ack. A client whose hello lacks `task_cancelled`, no ack in time, or `failed > 0` (an up
that could not be posted) fails closed: the global stop with source `replace_timeout`, and the next task
never starts. One `replace` span per hand-off (agent, app, ms from the cancel instant, outcome; never a
task id or text)."""

import asyncio
import contextlib
import logging
import secrets
from collections.abc import Awaitable, Callable
from typing import Any, Final

from hc.core.clock import Clock
from hc.core.ids import AgentId
from hc.session.stop import StopSwitch
from hc.wire.act import TaskCancelBody
from hc.wire.codec import TaskCancel, TaskCancelled
from hc.wire.common import SESSION_AGENT

log = logging.getLogger("hc.session.task_handoff")
REPLACE_ACK_S: Final = 2.0  # the client's bounded release: one act + a bring step's exit or a hold's restore
STOP_SOURCE: Final = "replace_timeout"


class CancelAcks:
    """The router delivers `task_cancelled` here; only an expected (agent, task_seq) is taken."""

    def __init__(self) -> None:
        self._pending: dict[tuple[str, int], asyncio.Future[TaskCancelled]] = {}
        self.dropped = 0  # unexpected or session-agent acks (a count only)

    def expect(self, agent: str, seq: int) -> asyncio.Future[TaskCancelled]:
        future: asyncio.Future[TaskCancelled] = asyncio.get_running_loop().create_future()
        self._pending[(agent, seq)] = future
        return future

    def forget(self, agent: str, seq: int) -> None:
        self._pending.pop((agent, seq), None)

    def deliver(self, message: TaskCancelled) -> None:
        key = (message.agent, message.body.task_seq)
        future = None if message.agent == SESSION_AGENT else self._pending.get(key)
        if future is None or future.done():
            self.dropped += 1
            return
        future.set_result(message)


def task_cancel_message(agent: str, seq: int, ts_ns: int) -> TaskCancel:
    return TaskCancel(v=1, id=f"msg_{secrets.token_hex(12)}", agent=agent, ts_ns=ts_ns, type="task_cancel",
                      body=TaskCancelBody(task_seq=seq))  # fmt: skip


async def handoff(
    *, send: Callable[[Any], Awaitable[None]], acks: CancelAcks, agent: str, seq: int, start_ns: int,
    clock: Clock, timing: Any, app: str | None, switch: StopSwitch, client_ok: bool,
    limit_s: float = REPLACE_ACK_S, unwound: asyncio.Event | None = None,
) -> bool:  # fmt: skip
    """True iff the client acknowledged cleanly, the replaced task unwound (`unwound`, set when its run has
    returned: run_tracked's wait, the cursor hide, `session.aclose()` and the route's pool), both within
    `limit_s` of the cancel instant (security review L1), and nothing stopped meanwhile."""
    if not client_ok:
        _span(timing, agent, app, clock, start_ns, "timeout")
        switch.stop(STOP_SOURCE)
        return False
    future = acks.expect(agent, seq)
    answer: TaskCancelled | None = None
    done = False
    try:
        try:
            async with asyncio.timeout(limit_s):  # one bound: the write, the ack and the old task's unwind
                await send(task_cancel_message(agent, seq, clock.monotonic_ns()))
                answer = await asyncio.shield(future)
                if answer.body.failed == 0 and unwound is not None:
                    await unwound.wait()
                done = True
        except asyncio.CancelledError:
            _span(timing, agent, app, clock, start_ns, "stopped")
            raise
        except Exception as err:  # a timeout, or the send failed: no clean hand-off
            log.warning("task hand-off not complete: %s", type(err).__name__)
    finally:
        acks.forget(agent, seq)
    if answer is None or answer.body.failed > 0 or not done:
        _span(timing, agent, app, clock, start_ns, "failed" if answer and answer.body.failed else "timeout")
        switch.stop(STOP_SOURCE)
        return False
    _span(timing, agent, app, clock, start_ns, "acked")
    return not switch.stopped


def _span(timing: Any, agent: str, app: str | None, clock: Clock, start_ns: int, outcome: str) -> None:
    if timing is None:
        return
    with contextlib.suppress(Exception):
        timing.span(agent=AgentId(agent), span="replace", ms=max(0, clock.monotonic_ns() - start_ns) / 1e6,
                    app=app, outcome=outcome)  # fmt: skip
