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
- F153 (ADR 0053): each task gets its own confirmation pop-up: an AppPrompter, a ConfirmQueue registered with
  the tree's StopSwitch for the task's life (unregistered when it ends), and a LiveConfirm with the pop-up's
  tier policy, passed to `run_one(card=)`. The tree's `live` and `act_sender` are F120's seams (literal
  False / None until then, guardrail G-C6), so in production no app-tree decision is Live and no card shows.
  `on_confirm` hands the app's `confirm_view` / `confirm_reply` to the running task's prompter only.
"""

import asyncio
import contextlib
from collections import deque
from collections.abc import Callable
from typing import Any, Final

from hc.app import channel
from hc.app.confirm_messages import ConfirmReply, ConfirmView
from hc.app.confirm_tier import pop_up_tier
from hc.app.progress import Counts, ProgressFeed
from hc.app.prompter import STALE, AppPrompter, launch_for
from hc.app.result import Stage, classify
from hc.app.task_messages import Result
from hc.cli.task_body import run_one, settings_for
from hc.core.refs import AppRef
from hc.session import observe_once
from hc.session.confirm import ConfirmQueue, LoopClock
from hc.session.live_confirm import LiveConfirm, NullHold
from hc.session.observe_once import Outcome
from hc.session.run_once import check_task
from hc.session.session import RUN_AGENT, Session, build_session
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
        self.prompter: AppPrompter | None = None  # F153: the running task's pop-up, while it runs
        self._card: str | None = None  # F153: the running task's last card ending other than yes
        self._retired: set[str] = set()  # F153: every card id this tree closed (prompter rule r6)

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
        self.current, self.started, self._counts, self._card = task.id, False, Counts(), None
        self.queue.put_nowait(task)

    def finish(self, stage: Stage, code: int, counts: Counts) -> None:
        """The current task's one result; a no-op when there is none (already finished)."""
        if self.current is None:
            return
        task_id, self.current = self.current, None
        stop = self.switch.source if self.switch.stopped else None
        outcome, reason = classify(stage, code, counts, stop, self._card)
        self._send(task_id, outcome, reason, counts)

    def abandon(self, code: int = 0) -> None:
        """At the tree's end: a task that never started is `stopped`; a running one gets its result now.
        `code` is the tree's own outcome (the link's: 3 for a client that left without Accessibility)."""
        self.finish("turn" if self.started else "queued", code, self._counts)

    def on_confirm(self, message: ConfirmView | ConfirmReply) -> None:
        """F153: the app's view or reply goes to the running task's prompter, and nowhere else."""
        prompter = self.prompter
        if prompter is None:
            if isinstance(message, ConfirmReply):
                self._err(STALE)
            return
        if isinstance(message, ConfirmView):
            prompter.on_view(message)
        else:
            prompter.on_reply(message)

    def _ended(self, code: str) -> None:
        if code != "yes":
            self._card = code

    def _pop_up(
        self, tree: Any, session: Session, task_id: str, timing: Any
    ) -> tuple[LiveConfirm, ConfirmQueue]:
        """F153: this task's pop-up (one queue per task; registered by the caller)."""
        clock = tree.cfg.confirm_clock or LoopClock()

        prompter = AppPrompter(send=self._send_confirm, clock=clock, task=task_id,
                               stopped=self.switch.is_stopped, err=self._err,
                               launch=launch_for(lambda: session.ctx), retired=self._retired)  # fmt: skip
        queue = ConfirmQueue(prompter, clock=clock)
        prompter.waiting = lambda: queue.waiting
        self.prompter = prompter
        card = LiveConfirm(queue, session, armed=tree.live, out=NullHold(), clock=clock, timing=timing,
                           tier=pop_up_tier, on_end=self._ended)  # fmt: skip
        return card, queue

    def _send_confirm(self, line: bytes) -> None:
        if self.io is not None:
            self.io.send_confirm(line)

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
                                    timing=link.timing, live=tree.live,
                                    acts=tree.act_sender(link))  # fmt: skip
            if isinstance(session, Outcome):
                code = session.code
                await route.aclose()
                return
            feed.bind(session)
            sender = session.acts
            if sender is not None:  # F120's Live app tree: acts answer through this task's router
                sender.bind(send)
                router.acts, router.brings = sender.results, sender.bring_results
            card, queue = self._pop_up(tree, session, task.id, link.timing)
            self.switch.register_queue(queue, self._err)
            stage = "turn"
            tree.state("working", channel.AppInfo(bundle_id=target.bundle_id, name=target.name))
            try:
                outcome = await run_one(session, task.text, settings_for(route, cfg.settings),
                                        switch=tree.switch, send=send, inbox=router.inbox, lost=lost,
                                        clock=cfg.clock, timing=link.timing, out=_discard,
                                        err=_discard, card=card)  # fmt: skip
                code = outcome.code
            finally:
                self.switch.unregister_queue(queue)
                self.prompter = None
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
