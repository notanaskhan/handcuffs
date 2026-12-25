"""The task slot of an `hc session` tree (F180, ADR 0036; F101 ADR 0032; F185, ADR 0051).

`AppTasks` owns the one running task a tree has for the menu-bar app (typed or a final voice transcript):
- `accept` takes a channel `task` (synchronous, no `await`: guardrail G-R3):
  - a duplicate id (the current one or one of the last SEEN_MAX) is dropped with a fixed stderr line, no
    result;
  - `blocked` (the mic is open and not finishing, F102 L2) → `result{failed, busy}`; the running task is
    untouched;
  - nothing running or waiting → it becomes current and is queued;
  - otherwise it **replaces** (launch.md L18), once its text passes `check_task` and has something besides
    whitespace and control characters (else `result{failed, bad_task}`, and nothing is cancelled):
    - a task already waiting as `next` gets `result{stopped, replaced}`; the new one waits instead (O5/O6);
    - the current task still queued (not started) gets `result{stopped, replaced}` at once; no client round
      trip;
    - the current task's turn has returned (`turn_done`, only `session.aclose()` left): the new one waits as
      `next` and the current one keeps its own outcome (Rev 2.1 R2.1-4);
    - the current task is running: its `TaskScope` is cancelled now (the cancel instant,
      hc.session.task_scope), it is marked replaced, the new one waits as `next`, and the client round trip is
      due (`pending_cancel`).
- `serve` runs tasks one at a time until `quit`: each dequeued task is re-checked before it starts (Rev 2 R6);
  after a run, a due round trip (hc.session.task_handoff) must succeed before `next` starts; no `ready` is
  sent while a task waits.
- `run_body` is one task: the scope, the feed, the `task_seq`, then `turn` (the seam;
  hc.cli.app_turn.real_turn).
- Exactly one `result` per accepted id (`finish`; a replaced task's is `stopped/replaced`, hc.app.result row
  0); `abandon` gives a queued, unfinished or waiting one its result before the tree's `ended`.
- A lost client (`peer_lost`) is never classified inside `run`: the stop cancels the task before the link can
  read the client's exit code. `run` leaves the result to `abandon(code)` at the tree's end, which gets the
  link's outcome (hc.cli.link: exit 3 when the client left because Accessibility isn't granted), so the bar
  says not_trusted, not "the connection to the app was lost" (live finding 2026-12-18).
- F153 (ADR 0053): each task gets its own confirmation pop-up: an AppPrompter, a ConfirmQueue registered with
  the tree's StopSwitch for the task's life (unregistered when it ends), and a LiveConfirm with the pop-up's
  tier policy, passed to `run_one(card=)`. The tree's `live` and `act_sender` are F120's seams (literal
  False / None until then, guardrail G-C6), so in production no app-tree decision is Live and no card shows.
  `on_confirm` hands the app's `confirm_view` / `confirm_reply` to the running task's prompter only.
- task-stream (app channel 1.12): a task that `follows` the current one joins it instead of replacing it
  (hc.cli.app_follow); its id shares the current task's result. Release 2: one that says "instead" replaces
  it, carrying the running task's text as context (hc.session.follow_ups.replaces).
"""

import asyncio
import contextlib
import unicodedata
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any, Final

from hc.app import channel
from hc.app.confirm_messages import ConfirmReply, ConfirmView
from hc.app.confirm_tier import pop_up_tier
from hc.app.progress import Counts, ProgressFeed
from hc.app.prompter import STALE, AppPrompter, launch_for
from hc.app.result import Stage, classify
from hc.app.task_messages import Result
from hc.cli.app_follow import Slot
from hc.cli.app_turn import NO_OUTCOME, TurnCtx, TurnEnv, real_turn
from hc.session import follow_ups
from hc.session.confirm import ConfirmQueue, LoopClock
from hc.session.live_confirm import LiveConfirm, NullHold
from hc.session.observe_once import GenFloor, Outcome
from hc.session.run_once import check_task
from hc.session.session import RUN_AGENT, Session
from hc.session.stop import StopSwitch
from hc.session.task_handoff import CancelAcks
from hc.session.task_scope import REPLACED_LINE, TaskScope

__all__ = ["BUSY", "DUPLICATE", "NO_OUTCOME", "REPLACED", "SEEN_MAX", "AppTasks", "TurnCtx", "TurnEnv"]

BUSY: Final = "hc: session busy"
DUPLICATE: Final = "hc: session: duplicate task id"
REPLACED: Final = REPLACED_LINE
SEEN_MAX: Final = 64
# (task_seq, cancel instant ns, the replaced run has returned) -> the next task may start
Handoff = Callable[[int, int, asyncio.Event], Awaitable[bool]]


class AppTasks:
    def __init__(self, switch: StopSwitch, io: Any, err: Callable[[str], None], *,
                 now_ns: Callable[[], int] | None = None) -> None:  # fmt: skip
        self.switch, self.io, self._err = switch, io, err
        self._now_ns = now_ns or (lambda: 0)
        self.queue: asyncio.Queue[channel.Task] = asyncio.Queue(maxsize=1)
        self.current: str | None = None  # queued or running (its result not sent yet)
        self.started = False
        self.next: channel.Task | None = None  # waits for the current one's end (and its round trip)
        self.task_seq = 0  # the tree's task epoch (ADR 0051): every started task gets the next one
        self.acks = CancelAcks()
        self.turn: Callable[[TurnCtx], Awaitable[None]] = real_turn
        self.app: str | None = None  # the running task's target (the `replace` span)
        self._seen: deque[str] = deque(maxlen=SEEN_MAX)
        self._counts = Counts()  # the running task's, for a result `abandon` gives after a lost client
        self.prompter: AppPrompter | None = None  # F153: the running task's pop-up, while it runs
        self._card: str | None = None  # F153: the running task's last card ending other than yes
        self._retired: set[str] = set()  # F153: every card id this tree closed (prompter rule r6)
        self._queue: ConfirmQueue | None = None  # F153: the running task's pop-up queue
        self._scope: TaskScope | None = None
        self._turn_done = False
        self._replaced = False
        self._cancel: tuple[int, int] | None = None  # (task_seq, cancel instant) of a replaced running task
        self._handoff: Handoff | None = None  # set by `serve`: started at the cancel instant (security L1)
        self._handing: asyncio.Future[bool] | None = None
        self._unwound: asyncio.Event | None = None  # set once the replaced task's run has returned
        self._ctx: TurnCtx | None = None
        # F120: one gen floor for the tree's life (F185-SEC L2: a late observation of an earlier task never
        # answers a later one; the real client's gens rise for its process life); Live trees' feeds read Live
        # records; `feed` is the running task's (the tree's act sender emits there).
        self.floor = GenFloor()
        self.live_feed = False
        self.feed: ProgressFeed | None = None
        self.follow = Slot()  # task-stream: the current task's follow-ups, and the last ended task

    @property
    def busy(self) -> bool:
        return self.current is not None or self.next is not None

    @property
    def pending_cancel(self) -> tuple[int, int] | None:
        return self._cancel

    # --- from the app
    # ----------------------------------------------------------------------------------------

    def accept(self, task: channel.Task, *, blocked: bool = False) -> None:
        if task.id == self.current or task.id in self._seen:
            self._err(DUPLICATE)
            return
        self._seen.append(task.id)
        if blocked:
            self._err(BUSY)
            self._send(task.id, "failed", "busy", Counts())
            return
        if task.follows is not None:
            if follow_ups.replaces(task.text) and task.follows == self.current and self.busy:
                task = self.follow.instead(task)  # Release 2: "instead" replaces the running task
            elif _runnable(task.text) and self._joined(task):
                return
            else:
                task = self.follow.carried(task, self._now_ns()) if not self.busy else task
        if not self.busy:
            self._become(task)
            self.queue.put_nowait(task)
            return
        if not _runnable(task.text):  # nothing that can't run ever cancels (I7)
            self._send(task.id, "failed", "bad_task", Counts())
            return
        if self.next is not None:
            for replaced in (*self.follow.next_joined, self.next.id):
                self._send(replaced, "stopped", "replaced", Counts())
            self.follow.next_joined = []
            self.next = task
            return
        if self.current is not None and not self.started:
            self._replace_queued(task)
            return
        self.next = task
        if self._turn_done or self.current is None:
            return  # its turn already returned: it keeps its outcome (R2.1-4)
        self._replaced = True
        self._cancel = (self.task_seq, self._now_ns())
        if self._scope is not None:
            self._scope.cancel()  # the cancel instant
        else:
            self._err(REPLACED)
        if self._ctx is not None:
            self.app = self._ctx.app
        self._start_handoff()

    def _joined(self, task: channel.Task) -> bool:
        """task-stream: the speech continues the current task (its follow-ups) or the waiting one (its
        text)."""
        queue = self.follow.current
        if task.follows == self.current and not self._replaced and queue is not None:
            return queue.add(task.id, task.text)
        if self.next is not None and task.follows == self.next.id:
            merged = self.follow.join_next(self.next, task)
            if merged is not None:
                self.next = merged
                return True
        return False

    def _become(self, task: channel.Task, joined: list[str] | None = None) -> None:
        self.current, self.started, self._counts = task.id, False, Counts()
        self.follow.begin(task, joined)

    def _start_handoff(self) -> None:
        """The client round trip starts at the cancel instant (contract 0.2 step 5): the fence goes up while
        the old task still unwinds, and one bound covers the ack and the unwind (security review L1). A
        global stop cancels it (tracked by the switch)."""
        if self._handoff is None or self._cancel is None or self._handing is not None:
            return
        seq, start = self._cancel
        self._unwound = asyncio.Event()
        self._handing = asyncio.ensure_future(self._handoff(seq, start, self._unwound))
        self.switch.track(RUN_AGENT.id, self._handing)

    def _replace_queued(self, task: channel.Task) -> None:
        assert self.current is not None
        for replaced in self.follow.finished(self.current, self._now_ns()):
            self._send(replaced, "stopped", "replaced", Counts())
        self._send(self.current, "stopped", "replaced", Counts())
        with contextlib.suppress(asyncio.QueueEmpty):
            self.queue.get_nowait()  # gone already if the serve loop took it (it re-checks: R6)
        self._become(task)
        self.queue.put_nowait(task)

    # --- results
    # ---------------------------------------------------------------------------------------------

    def finish(self, stage: Stage, code: int, counts: Counts) -> None:
        """The current task's one result; a no-op when there is none (already finished)."""
        if self.current is None:
            return
        task_id, self.current = self.current, None
        replaced, self._replaced = self._replaced, False
        stop = self.switch.source if self.switch.stopped else None
        outcome, reason = classify(stage, code, counts, stop, self._card, replaced=replaced)
        for joined in self.follow.finished(task_id, self._now_ns()):  # task-stream: before the task's own
            self._send(joined, outcome, reason, counts)
        self._send(task_id, outcome, reason, counts)

    def abandon(self, code: int = 0) -> None:
        """At the tree's end: a task that never started is `stopped`; a running one gets its result now; a
        waiting one (never started) is `stopped` (Rev 2 R10). `code` is the tree's own outcome (the link's: 3
        for a client that left without Accessibility)."""
        self.finish("turn" if self.started else "queued", code, self._counts)
        waiting, self.next = self.next, None
        if waiting is not None:
            for task_id in (*self.follow.next_joined, waiting.id):
                self._send(task_id, "stopped", None, Counts())
            self.follow.next_joined = []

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

    def _pop_up(self, tree: Any, session: Session, ctx: TurnCtx, timing: Any) -> LiveConfirm:
        """F153: this task's pop-up: one queue, registered with the tree's switch (a global stop) and the
        task's scope (F185: a replacement cancels its cards, never approves them); `_close_card` takes it
        out of the switch when the task ends (the scope dies with the task)."""
        task_id = ctx.task.id
        clock = tree.cfg.confirm_clock or LoopClock()

        prompter = AppPrompter(send=self._send_confirm, clock=clock, task=task_id,
                               stopped=self.switch.is_stopped, err=self._err,
                               launch=launch_for(lambda: session.ctx), retired=self._retired,
                               replaced=lambda: ctx.scope.cancelled)  # fmt: skip
        queue = ConfirmQueue(prompter, clock=clock)
        prompter.waiting = lambda: queue.waiting
        self.prompter = prompter
        card = LiveConfirm(queue, session, armed=tree.live, out=NullHold(), clock=clock, timing=timing,
                           tier=pop_up_tier, on_end=self._ended)  # fmt: skip
        self._queue = queue
        self.switch.register_queue(queue, self._err)
        ctx.scope.register_queue(queue, self._err)
        return card

    def _close_card(self) -> None:
        if self._queue is not None:
            self.switch.unregister_queue(self._queue)
        self._queue, self.prompter = None, None

    def _send_confirm(self, line: bytes) -> None:
        if self.io is not None:
            self.io.send_confirm(line)

    def _lost(self) -> bool:
        return self.switch.stopped and self.switch.source == "peer_lost"

    def _send(self, task_id: str, outcome: Any, reason: Any, counts: Counts) -> None:
        asked = counts.question if (outcome, reason) == ("cancelled", "needs_answer") else None
        app_name = counts.failed_app if (outcome, reason) == ("failed", "launch_failed") else None
        result = Result(task=task_id, agent=str(RUN_AGENT.id), outcome=outcome, reason=reason,
                        planned=min(counts.planned, 999), denied=min(counts.denied, 999),
                        question=asked, app_name=app_name,
                        answer=counts.answer if outcome in ("done", "partial") else None)  # fmt: skip
        if self.io is not None:
            with contextlib.suppress(ValueError):
                self.io.send_result(result)

    def _progress(self, progress: Any) -> None:
        if self.io is not None:
            self.io.send_progress(progress)

    # --- running
    # ---------------------------------------------------------------------------------------------

    async def serve(self, quit: asyncio.Event, run: Callable[[channel.Task], Awaitable[None]],
                    handoff: Handoff) -> None:  # fmt: skip
        """Tasks one at a time until `quit` (a `bye`): a task and a bye in one read, the bye wins (M38)."""
        self._handoff = handoff
        while True:
            getter = asyncio.ensure_future(self.queue.get())
            quitter = asyncio.ensure_future(quit.wait())
            try:
                done, _ = await asyncio.wait({getter, quitter}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for waiter in (getter, quitter):
                    waiter.cancel()
            if getter not in done or quit.is_set():
                return
            task: channel.Task | None = getter.result()
            while task is not None and not quit.is_set():
                await run(task)
                task = await self._after()
            if self.switch.stopped:
                return  # one stop per tree (in a tree, run_tracked cancels this first)

    async def _after(self) -> channel.Task | None:
        """After a run: the due client round trip (started at the cancel instant) must succeed, then the
        waiting task, if any."""
        if self._cancel is not None:
            self._start_handoff()  # serve sets the hand-off first, so this only covers a cancel before it
        handing, self._handing, self._cancel = self._handing, None, None
        if handing is not None:
            try:
                ok = await handing
            except asyncio.CancelledError:
                current = asyncio.current_task()
                if current is not None and current.cancelling() > 0:
                    raise
                ok = False  # the switch cancelled the hand-off: a global stop
            if not ok:
                return None
        if self.switch.stopped:
            return None
        task, self.next = self.next, None
        if task is not None:
            joined, self.follow.next_joined = self.follow.next_joined, []
            self._become(task, joined)
        return task

    async def run_body(
        self, task: channel.Task, state: Callable[..., None], env: TurnEnv | None = None
    ) -> None:
        if task.id != self.current or self.started or self.switch.stopped:
            return  # replaced (or the tree stopped) between dequeue and start: nothing of it runs (R6)
        self.task_seq += 1
        self.started, self._turn_done, self._replaced, self.app = True, False, False, None
        scope = TaskScope(RUN_AGENT.id, err=self._err)
        feed = self.feed = ProgressFeed(task.id, self._progress, live=self.live_feed)
        scope.register_feed(feed)
        self._scope = scope
        ctx = self._ctx = TurnCtx(task=task, task_seq=self.task_seq, scope=scope, feed=feed, floor=self.floor,
                      state=state, follow_ups=self.follow.current,
                      turn_done=self._mark_turn_done, env=env)  # fmt: skip
        self._card = None  # F153: this task's card ending, if any
        if env is not None:
            ctx.open_card = lambda session, timing: self._pop_up(env.tree, session, ctx, timing)
            ctx.close_card = self._close_card
        try:
            await self.turn(ctx)
        finally:
            self._scope, self._ctx, self._counts, self.app = None, None, feed.counts, ctx.app
            self.feed = None
            if self._unwound is not None:
                self._unwound.set()  # the replaced task's run has returned (security review L1)
                self._unwound = None
            if self._replaced or not self._lost():  # a lost client's result comes from `abandon` (module doc)
                if not self._replaced and not self.switch.stopped and self.next is None:
                    self.next = self.follow.left_over(task)  # task-stream: speech nobody took starts next
                self.finish(ctx.stage, ctx.code, feed.counts)
            if not self.switch.stopped and self.next is None and self._cancel is None:
                state("ready")

    def _mark_turn_done(self) -> None:
        self._turn_done = True

    async def run(self, tree: Any, link: Any, router: Any, hosts: frozenset[str], task: channel.Task,
                  send: Any, lost: asyncio.Event) -> None:  # fmt: skip
        await self.run_body(task, tree.state, TurnEnv(tree, link, router, hosts, send, lost))


def _runnable(text: str) -> bool:
    """`check_task` passes and something is left besides whitespace and control or format characters (the app
    removes those before sending; a text of nothing else never replaces a running task)."""
    if isinstance(check_task(text), Outcome):
        return False
    return any(not ch.isspace() and unicodedata.category(ch) not in ("Cc", "Cf") for ch in text)
