"""One task's own cancel (F185, ADR 0051; docs/sprints/F185.md § 0.2, § 2.1, Rev 2 R8, Rev 2.1 R2.1-1).

A new task replacing the running one is a task cancel, never the global stop (launch.md L18): the StopSwitch
flag, its hooks (the run's disarm) and every other task stay as they are. `cancel()` is synchronous and never
awaits, so nothing interleaves with it (the "cancel instant"). In order, each step on its own (one failing
never skips the next, the F034 rule):
1. every Session the task built is marked replaced (its turn end then sends no `bring_back`: the client's
   `task_cancel` owns the hold, Rev 2 R3) and halted (latched; tickets revoked; claim released; resolver
   cleared; hold waiters woken; the ActSender's unsent acts dropped and its waits ended);
1b. the task's progress feed is muted (no `progress` after the instant; its counts stay for the result);
2. its confirmation queues cancel every prompt `replaced` (never approved);
3. its tracked turn task is cancelled (the provider stream closes through `aclosing`);
4. only then logging: `cancelled_by_replace` records (ids only) and the fixed line `hc: session: task
   replaced`.

Anything registered after the cancel is halted, muted or cancelled at once. A second `cancel()` is a no-op.
"""

import asyncio
import logging
from collections.abc import Callable
from typing import Any, Final, Protocol

from hc.core.ids import AgentId
from hc.session.confirm import ConfirmQueue
from hc.session.confirm_types import CancelReason, ConfirmRequest
from hc.session.stop import _log_cancelled

log = logging.getLogger("hc.session.task_scope")
REPLACED_LINE: Final = "hc: session: task replaced"
REPLACE_EVENT: Final = "cancelled_by_replace"


class Replaceable(Protocol):
    replaced: bool

    def halt(self) -> None: ...


class Mutable(Protocol):
    def mute(self) -> None: ...


class TaskScope:
    def __init__(self, agent: AgentId, *, err: Callable[[str], None]) -> None:
        self.agent = agent
        self._err = err
        self._cancelled = False
        self._sessions: list[Replaceable] = []
        self._feeds: list[Mutable] = []
        self._queues: list[tuple[ConfirmQueue, Callable[[str], None]]] = []
        self._tasks: list[asyncio.Future[Any]] = []

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    # --- registration --------------------------------------------------------------------------------------

    def register(self, session: Replaceable) -> None:
        self._sessions.append(session)
        if self._cancelled:
            _step(lambda: _replace(session))

    def register_feed(self, feed: Mutable) -> None:
        self._feeds.append(feed)
        if self._cancelled:
            _step(feed.mute)

    def register_queue(self, queue: ConfirmQueue, emit: Callable[[str], None]) -> None:
        self._queues.append((queue, emit))
        if self._cancelled:
            _step(lambda: _log_cancelled(queue.cancel_all(CancelReason.REPLACED), emit, REPLACE_EVENT))

    def track(self, task: asyncio.Future[Any]) -> None:
        self._tasks.append(task)
        if self._cancelled:
            _step(task.cancel)

    # --- the cancel ----------------------------------------------------------------------------------------

    def cancel(self) -> int:
        """Synchronous: replace and halt, mute, cancel confirmations, cancel the turn; then log. Returns the
        number of tasks plus confirmations cancelled (0 for a repeat)."""
        if self._cancelled:
            return 0
        self._cancelled = True
        for session in list(self._sessions):
            _step(lambda s=session: _replace(s))  # type: ignore[misc]
        for feed in list(self._feeds):
            _step(feed.mute)
        cancelled: list[tuple[list[ConfirmRequest], Callable[[str], None]]] = []
        for queue, emit in list(self._queues):
            try:
                cancelled.append((queue.cancel_all(CancelReason.REPLACED), emit))
            except Exception as err:
                log.warning("replace: a confirmation queue raised %s", type(err).__name__)
        tasks = [task for task in self._tasks if not task.done()]
        for task in tasks:
            _step(task.cancel)
        for requests, emit in cancelled:
            _log_cancelled(requests, emit, REPLACE_EVENT)
        _step(lambda: self._err(REPLACED_LINE))
        return len(tasks) + sum(len(requests) for requests, _ in cancelled)


def _replace(session: Replaceable) -> None:
    try:
        session.replaced = True
    finally:
        session.halt()


def _step(call: Callable[[], object]) -> None:
    try:
        call()
    except Exception as err:  # one broken step never keeps the rest of the task running
        log.warning("replace: a step raised %s", type(err).__name__)
