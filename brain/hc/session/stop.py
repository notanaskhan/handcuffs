"""The brain's one stop path (F034, spec S-7, plan.md 5.3).

One `StopSwitch` per client session, shared by every agent's Session. Every trigger calls `stop(source)`:
a wire `stop` from the client (gesture, button, permission_lost; hc.session.router), SIGINT/SIGTERM/SIGHUP
in the CLI (signal) and a lost client (peer_lost; hc.cli.link). The menu-bar Stop (Phase 4) will too.

`stop()` is synchronous: it never awaits, so nothing interleaves with it. In order:
1. the flag is set, first, so any code that runs afterwards sees it; then the stop hooks run (F036: the run's
   disarm and `ArmExchange.on_stop`, on the event-loop thread);
2. every registered Session halts: latched stopped (no reset: only a new session clears it), claims
   released, the shown resolver cleared, hold waiters woken (they are then refused), tickets revoked;
3. every registered ConfirmQueue cancels its active and queued prompts (CancelReason.STOPPED);
4. every tracked agent task (a turn: provider stream, observe wait, gate and decision awaits, dispatch
   loop) is cancelled; streams close through `contextlib.aclosing(stream_turn(...))`;
5. only then is anything logged (`cancelled_by_stop`, ids only), each write wrapped: a failing logger
   never leaves anything running and never loses the report.
The caller replies `stopped` at once: it means "nothing more will be issued for this session", which the
flag checks guarantee (Session.submit, Dispatcher, run_once). The cancelled tasks unwind in the background
(`drained()`, bounded); the switch keeps a strong reference to that unwind task.
"""

import asyncio
import contextlib
import json
import logging
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any, Final, Literal, Protocol

from hc.core.ids import AgentId
from hc.core.printable import safe_text
from hc.core.refs import AgentRef, AppRef
from hc.core.spans import SpanRecorder
from hc.session import observe_text
from hc.session import run_text as text
from hc.session.confirm import ConfirmQueue
from hc.session.confirm_types import CancelReason, ConfirmRequest
from hc.session.observe_once import Outcome

log = logging.getLogger("hc.session.stop")
Source = Literal["gesture", "button", "signal", "peer_lost", "permission_lost", "replace_timeout"]
SOURCES: Final = frozenset({"gesture", "button", "signal", "peer_lost", "permission_lost", "replace_timeout"})
STOP_UNWIND_S: Final = 1.0


class Halting(Protocol):
    @property
    def agent(self) -> AgentRef: ...

    @property
    def target(self) -> AppRef: ...

    def halt(self) -> None: ...


@dataclass(frozen=True, slots=True)
class StopReport:
    cancelled: int  # tasks cancelled plus confirmations cancelled
    first: bool  # False for a repeat stop (a no-op)


class StopSwitch:
    def __init__(self, *, unwind_s: float = STOP_UNWIND_S) -> None:
        self._stopped = False
        self._source: str | None = None
        self._unwind_s = unwind_s
        self._sessions: list[Halting] = []
        self._queues: list[tuple[ConfirmQueue, Callable[[str], None]]] = []
        self._tasks: dict[asyncio.Future[Any], AgentId] = {}
        self._unwinding: asyncio.Task[None] | None = None
        self._hooks: list[tuple[Callable[[], None], asyncio.AbstractEventLoop]] = []

    @property
    def stopped(self) -> bool:
        return self._stopped

    @property
    def source(self) -> str | None:
        return self._source

    def is_stopped(self) -> bool:
        return self._stopped

    # --- registration --------------------------------------------------------------------------------------

    def register(self, session: Halting) -> None:
        """An agent's Session (once; a repeat is ignored). Registered after the stop, it halts at once."""
        if any(known is session for known in self._sessions):
            return
        self._sessions.append(session)
        if self._stopped:
            _halt(session)

    def register_queue(self, queue: ConfirmQueue, emit: Callable[[str], None]) -> None:
        """A ConfirmQueue and where its `cancelled_by_stop` lines go. Registered after the stop, it is
        cancelled at once."""
        self._queues.append((queue, emit))
        if self._stopped:
            _log_cancelled(queue.cancel_all(CancelReason.STOPPED), emit)

    def unregister_queue(self, queue: ConfirmQueue) -> None:
        """F153: a per-task queue leaves when its task ends (an app tree runs many tasks); a stop after that
        never touches it. Unknown queues are ignored."""
        self._queues = [(q, e) for q, e in self._queues if q is not queue]

    def track(self, agent: AgentId, task: asyncio.Future[Any]) -> None:
        """An agent's running task (its turn). Tracked after the stop, it is cancelled at once."""
        if self._stopped:
            task.cancel()
            return
        self._tasks[task] = agent
        task.add_done_callback(lambda done: self._tasks.pop(done, None))

    def add_stop_hook(self, hook: Callable[[], None]) -> None:
        """F036: a synchronous hook run right after the flag is set, before sessions halt (the run's disarm).
        It always runs on the event-loop thread it was added from: a stop raised on another thread schedules
        it there. Added after the stop, it runs at once. A raising hook is logged by type name only."""
        loop = asyncio.get_running_loop()
        self._hooks.append((hook, loop))
        if self._stopped:
            _run_hook(hook, loop)

    # --- the stop ------------------------------------------------------------------------------------------

    def stop(self, source: str) -> StopReport:
        """Synchronous: flag, halt, cancel; then log. A repeat stop is a no-op (cancelled=0)."""
        if self._stopped:
            return StopReport(0, first=False)
        self._stopped = True
        self._source = source if source in SOURCES else "signal"
        for hook, loop in list(self._hooks):
            _run_hook(hook, loop)
        for session in list(self._sessions):
            _halt(session)
        cancelled_requests: list[tuple[list[ConfirmRequest], Callable[[str], None]]] = []
        for queue, emit in list(self._queues):
            try:
                cancelled_requests.append((queue.cancel_all(CancelReason.STOPPED), emit))
            except Exception as err:  # never leave the other queues or the tasks running
                log.warning("stop: a confirmation queue raised %s", type(err).__name__)
        tasks = [task for task in self._tasks if not task.done()]
        for task in tasks:
            task.cancel()
        count = len(tasks) + sum(len(requests) for requests, _ in cancelled_requests)
        for requests, emit in cancelled_requests:
            _log_cancelled(requests, emit)
        self._start_unwind(tasks)
        return StopReport(count, first=True)

    def record_spans(self, timing: SpanRecorder | None, ms: float) -> None:
        """One `stop` span per registered agent (agent and app; no text). Never raises."""
        if timing is None:
            return
        for session in list(self._sessions):
            try:
                timing.span(agent=session.agent.id, span="stop", ms=max(0.0, ms),
                            app=session.target.bundle_id, outcome="stopped")  # fmt: skip
            except Exception as err:
                log.warning("stop: span write failed: %s", type(err).__name__)

    async def drained(self, timeout_s: float | None = None) -> None:
        """Wait (bounded) for the cancelled tasks to finish unwinding."""
        unwinding = self._unwinding
        if unwinding is not None and not unwinding.done():
            await asyncio.wait({unwinding}, timeout=self._unwind_s if timeout_s is None else timeout_s)

    def _start_unwind(self, tasks: list[asyncio.Future[Any]]) -> None:
        if not tasks:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._unwinding = loop.create_task(_await_unwind(tasks, self._unwind_s), name="stop-unwind")


async def _await_unwind(tasks: list[asyncio.Future[Any]], timeout_s: float) -> None:
    done, pending = await asyncio.wait(tasks, timeout=timeout_s)
    for task in done:  # retrieved here, so an unwinding error never logs "exception never retrieved"
        if not task.cancelled():
            task.exception()
    if pending:
        log.warning("stop: %d task(s) still unwinding after %.1f s", len(pending), timeout_s)


def _run_hook(hook: Callable[[], None], loop: asyncio.AbstractEventLoop) -> None:
    try:
        on_loop = asyncio.get_running_loop() is loop
    except RuntimeError:
        on_loop = False
    if on_loop:
        _call_hook(hook)
        return
    try:
        loop.call_soon_threadsafe(_call_hook, hook)
    except RuntimeError as err:  # the loop is closed: nothing left to disarm through
        log.warning("stop: a stop hook could not be scheduled: %s", type(err).__name__)


def _call_hook(hook: Callable[[], None]) -> None:
    try:
        hook()
    except Exception as err:  # a hook never blocks the stop
        log.warning("stop: a stop hook raised %s", type(err).__name__)


def _halt(session: Halting) -> None:
    try:
        session.halt()
    except Exception as err:  # one broken session never keeps the others running
        log.warning("stop: a session halt raised %s", type(err).__name__)


def _log_cancelled(
    requests: list[ConfirmRequest], emit: Callable[[str], None], event: str = "cancelled_by_stop"
) -> None:
    """One human line and one JSON record per cancelled confirmation: ids, agent, app and tier only. Building
    and writing them is all inside the try: nothing here can escape into the stop (security review).
    `event` is `cancelled_by_replace` for a task replacement (F185, hc.session.task_scope)."""
    for request in requests:
        try:
            who = f"[{safe_text(request.agent.name, 40)} · {safe_text(request.app.name, 40)}]"
            record = {
                "event": event, "kind": "confirmation", "agent": str(request.agent.id),
                "app": request.app.bundle_id, "action_id": str(request.action_id),
                "decision_id": request.decision_id, "turn": str(request.turn_id), "tier": request.tier.value,
            }  # fmt: skip
            emit(f"{event}: {who} confirmation ({request.tier.value})")
            emit(json.dumps(record, sort_keys=True, ensure_ascii=True, separators=(",", ":")))
        except Exception as err:
            log.warning("stop: log write failed: %s", type(err).__name__)


def stopped_outcome(source: str | None) -> Outcome:
    """The run's outcome after a stop: a lost client keeps the lost-session outcome (the CLI then checks
    the client's exit code, e.g. for missing Accessibility); every other source is exit 15."""
    if source == "peer_lost":
        return Outcome(observe_text.EXIT_NO_OBSERVATION, stderr=observe_text.DISCONNECTED, lost=True)
    return Outcome(text.EXIT_STOPPED, stderr=text.STOPPED)


class Scope(Protocol):
    """F185 (hc.session.task_scope.TaskScope): one task's own cancel, apart from the switch."""

    @property
    def cancelled(self) -> bool: ...

    def track(self, task: asyncio.Future[Any]) -> None: ...


async def run_tracked(
    switch: StopSwitch, agent: AgentId, work: Coroutine[Any, Any, Outcome], scope: Scope | None = None
) -> Outcome:
    """Run an agent's work as a task the switch can cancel. A switch cancel becomes the stopped outcome;
    a cancel of the caller (a signal) cancels the work and propagates (exit 130). F185: with a `scope` (app
    trees only; never `hc run`), the scope's cancel (a replacement) becomes the stopped outcome too, with
    `scope.cancelled` true, never a CancelledError escaping to the caller."""
    task = asyncio.ensure_future(work)
    switch.track(agent, task)
    if scope is not None:
        scope.track(task)
    try:
        await asyncio.wait({task})
    except asyncio.CancelledError:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await asyncio.wait({task})
        raise
    current = asyncio.current_task()
    if current is not None and current.cancelling() > 0:
        raise asyncio.CancelledError
    if task.cancelled():
        if switch.stopped:
            return stopped_outcome(switch.source)
        if scope is not None and scope.cancelled:
            return stopped_outcome(None)
        raise asyncio.CancelledError
    return task.result()
