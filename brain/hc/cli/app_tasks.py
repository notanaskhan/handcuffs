"""The task slot of an `hc session` tree (F180, ADR 0036; F101 ADR 0032).

`AppTasks` owns the one task at a time a tree runs for the menu-bar app's task bar:
- `accept` (the F185 seam: replacing a running task changes this one function) takes a channel `task`:
  a duplicate id (the current one or one of the last SEEN_MAX) is dropped with a fixed stderr line and no
  result; a task while another is current gets `result{failed, busy}` at once and the current one runs on;
  otherwise it becomes current and is queued.
- `run` is the task body: `check_task`, `resolve_target`, the planner route, `build_session` with the progress
  feed as its `emit`, then `task_body.run_one` (the one body `hc run` uses; no second action path). Run text
  never leaves the brain except the feed's `progress` lines (hc.app.progress).
- Exactly one `result` per accepted id (`finish`); `abandon` gives a queued or unfinished one its `stopped`
  (or `client_lost`) result before the tree's `ended`.
- A lost client (`peer_lost`) is never classified inside `run`: the stop cancels the task before the link can
  read the client's exit code. `run` leaves the result to `abandon(code)` at the tree's end, which gets the
  link's outcome (hc.cli.link: exit 3 when the client left because Accessibility isn't granted), so the bar
  says not_trusted, not "the connection to the app was lost" (live finding 2026-12-18).
"""

import asyncio
import contextlib
from collections import deque
from collections.abc import Callable
from typing import Any, Final

from hc.app import channel
from hc.app.progress import Counts, ProgressFeed
from hc.app.result import Stage, classify
from hc.app.task_messages import Result
from hc.cli.task_body import run_one, settings_for
from hc.core.refs import AppRef
from hc.session import observe_once
from hc.session.observe_once import Outcome
from hc.session.run_once import check_task
from hc.session.session import RUN_AGENT, build_session
from hc.session.stop import StopSwitch

BUSY: Final = "hc: session busy"
DUPLICATE: Final = "hc: session: duplicate task id"
SEEN_MAX: Final = 64
NO_OUTCOME: Final = -1  # no stage returned an outcome (it raised): classify gives failed/internal


class AppTasks:
    def __init__(self, switch: StopSwitch, io: Any, err: Callable[[str], None]) -> None:
        self.switch, self.io, self._err = switch, io, err
        self.queue: asyncio.Queue[channel.Task] = asyncio.Queue(maxsize=1)
        self.current: str | None = None  # queued or running
        self.started = False
        self._seen: deque[str] = deque(maxlen=SEEN_MAX)
        self._counts = Counts()  # the running task's, for a result `abandon` gives after a lost client

    @property
    def busy(self) -> bool:
        return self.current is not None

    def accept(self, task: channel.Task, *, blocked: bool = False) -> None:
        """`blocked` (F102 LOW L2): the mic is open; the task is refused as busy, like a second one."""
        if task.id == self.current or task.id in self._seen:
            self._err(DUPLICATE)
            return
        self._seen.append(task.id)
        if self.current is not None or blocked:
            self._err(BUSY)
            self._send(task.id, "failed", "busy", Counts())
            return
        self.current, self.started, self._counts = task.id, False, Counts()
        self.queue.put_nowait(task)

    def finish(self, stage: Stage, code: int, counts: Counts) -> None:
        """The current task's one result; a no-op when there is none (already finished)."""
        if self.current is None:
            return
        task_id, self.current = self.current, None
        stop = self.switch.source if self.switch.stopped else None
        outcome, reason = classify(stage, code, counts, stop)
        self._send(task_id, outcome, reason, counts)

    def abandon(self, code: int = 0) -> None:
        """At the tree's end: a task that never started is `stopped`; a running one gets its result now.
        `code` is the tree's own outcome (the link's: 3 for a client that left without Accessibility)."""
        self.finish("turn" if self.started else "queued", code, self._counts)

    def _lost(self) -> bool:
        return self.switch.stopped and self.switch.source == "peer_lost"

    def _send(self, task_id: str, outcome: Any, reason: Any, counts: Counts) -> None:
        result = Result(task=task_id, agent=str(RUN_AGENT.id), outcome=outcome, reason=reason,
                        planned=min(counts.planned, 999), denied=min(counts.denied, 999))  # fmt: skip
        if self.io is not None:
            with contextlib.suppress(ValueError):
                self.io.send_result(result)

    async def run(self, tree: Any, link: Any, router: Any, hosts: frozenset[str], task: channel.Task,
                  send: Any, lost: asyncio.Event) -> None:  # fmt: skip
        cfg, self.started = tree.cfg, True
        feed = ProgressFeed(task.id, self._progress)
        stage: Stage = "check"
        code = NO_OUTCOME  # set only from a returned Outcome: an exception is never "done"
        try:
            bad = check_task(task.text)
            if isinstance(bad, Outcome):
                code = bad.code
                return
            stage = "resolve"
            target = observe_once.resolve_target(task.app)
            if isinstance(target, Outcome):
                code = target.code
                return
            stage = "route"
            route = tree.route(task.app)  # F102: the press's warmed route for this app, else a fresh one
            if isinstance(route, Outcome):
                code = route.code
                return
            stage = "build"
            session = build_session(target=AppRef(bundle_id=target.bundle_id, pid=None, name=target.name),
                                    self_bundle_ids=hosts, emit=feed, tickets=link.issuer, clock=cfg.clock,
                                    pool=route.pool, private=False,
                                    stop=tree.switch, decisions=route.decisions,
                                    timing=link.timing)  # fmt: skip
            if isinstance(session, Outcome):
                code = session.code
                await route.aclose()
                return
            feed.bind(session)
            stage = "turn"
            tree.state("working", channel.AppInfo(bundle_id=target.bundle_id, name=target.name))
            try:
                outcome = await run_one(session, task.text, settings_for(route, cfg.settings),
                                        switch=tree.switch, send=send, inbox=router.inbox, lost=lost,
                                        clock=cfg.clock, timing=link.timing, out=_discard,
                                        err=_discard)  # fmt: skip
                code = outcome.code
            finally:
                await session.aclose()
        finally:
            self._counts = feed.counts
            if not self._lost():  # a lost client's task gets its result from `abandon` (module doc)
                self.finish(stage, code, feed.counts)
            if not tree.switch.stopped:
                tree.state("ready")

    def _progress(self, progress: Any) -> None:
        if self.io is not None:
            self.io.send_progress(progress)


def _discard(_: str) -> None:
    return None
