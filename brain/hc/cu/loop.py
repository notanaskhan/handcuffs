"""vision-core: the computer-use turn (design note § 1), behind `acting = "vision"` (routing.toml [planner]).

`CuTask.turn` has run_once's turn signature, so `run_loop.turns` drives it: stop, the step cap, `done` /
`fail` and every ending work exactly as for the line grammar. One turn:
1. the first turn captures the screen and opens the history (task text, then the fenced AX context, then the
  screenshot); later turns send the last batch's results;
2. the provider's reply: a refusal ends the task (could not); no tool calls is `done` with its sentence;
3. the calls run in order (hc.cu.calls: hit-test -> gate -> ticket -> client); the first failure answers every
  later call with the docs' halt text;
4. after a batch that posted something and didn't end with a screenshot, a fresh capture goes on the last
  result, or `Screen unchanged.` when the frame is the same (no image resent);
5. vision-p2 (ADR 0076): when the user moves, clicks or types, the batch halts with nothing more posted, the
  panel shows "Paused — you're using the Mac", and after 1.5 s idle the loop goes on from a fresh screenshot
  (hc.cu.yield_wait); a stop ends the wait at once;
6. vision-speed (ADR 0077): a reply that ends with `task_done` after its actions ends the task as soon as
  those actions all ran (hc.cu.finish): no settle screenshot, no extra model turn just to say done;
7. task-stream (human 2026-12-24): what the user said after the task started (`settings.follow_ups`,
  hc.session.follow_ups) joins at the next turn boundary as a user text block ("The user added: ..."); a task
  that would end (no tool calls, or `task_done`) while some is queued goes on instead. Live only;
8. model roles (ADR 0086, hc.cu.escalate): after repeated failed batches the recovery role's model takes
  over for the rest of the task, from a fresh screenshot (at most once per task);
9. engine § 10.4 (hc.cu.reflex): before the first look, a simple command on the current page ("click
  Continue", "the first option", "the cheapest") runs on the live map with no planner call; anything else,
  or a step that changed nothing, goes on below as before;
10. Rehearsal runs one turn (the actions are gated and printed as planned, nothing is posted). Spend and
  timing go to the steps log (`cu_end`, integers only) and one cost line per task.
"""

import time
from typing import Any

from hc.core import withheld
from hc.core.action import Verb
from hc.core.ids import TurnId
from hc.cu import (
    ask,
    calls,
    early_act,
    early_clause,
    escalate,
    finish,
    labels,
    reflex,
    send_hold,
    streamed,
    unchanged,
    yield_wait,
)
from hc.cu import settled as batch_kinds
from hc.cu.actions import TOOLSET
from hc.cu.calls import HALT, Runner, State, capture, image_of
from hc.cu.client import CuClient
from hc.cu.prompt import SYSTEM, context_block, opening, withhold
from hc.observe.fence import fence
from hc.observe.table import ElementTable
from hc.providers.base import ProviderError
from hc.providers.computer_use import CuContent, CuResult
from hc.session import follow_ups as follow
from hc.session import heard, task_loop
from hc.session import run_text as text
from hc.session.observe_once import Outcome
from hc.session.stop import stopped_outcome
from hc.session.task_loop import Again, Capped, Finish

CAPTURE_FAILED = "couldn't see the screen (check Screen Recording permission, or Private mode is on)"
PRIVATE_WINDOW = "a private browsing window is in front; I don't look at private windows"
PROVIDER_FAILED = "the computer-use model didn't answer; nothing more was done"
PAUSED = "paused: you're using the Mac"
RESUMED = (
    "The user used the Mac, so you paused; they have stopped now. Check the screen below for what "
    "changed before going on."
)


class CuTask:
    def __init__(self, provider: Any) -> None:
        self.provider = provider
        self.history: Any = None
        self.state = State()
        self.pending: tuple[CuResult, ...] = ()
        self.roles = escalate.Escalation(provider)  # ADR 0086: planner, then recovery after repeated failure
        self.spend = self.roles.spends["planner"]
        self.prewarm_ms = 0  # ADR 0076: how long the early opening had run when the task claimed it
        self.settle_ms = 0  # ADR 0077: time spent on the after-batch screenshots
        self.done_early = 0  # ADR 0077: 1 when a trailing task_done ended the task (no extra turn)
        self.done_auto = 0  # ADR 0081: 1 when the loop ended a deterministic batch itself (no extra turn)
        self.early_ms = 0  # ADR 0086: how long before the task started its first (early) action landed
        self.early_steps = 0
        self.reflexed = False  # engine § 10.4: the reflex route was tried (once, before the first look)
        self.stream_call_ms = 0  # Release 2: the first streamed reply's model call -> first call complete
        self.stream_step_ms = 0  # ... -> its first step started
        self.partial_ms = 0  # Release 2: the stable partial -> the first early action done

    async def turn(self, session: Any, task: str, io: Any, settings: Any, *, notes: tuple[str, ...] = (),
                   progress: Any = None) -> Any:  # fmt: skip
        del notes  # the line grammar's re-plan notes don't apply: the model sees every result itself
        tag = text.who(session.agent.name, session.target.name)
        client = CuClient(io.send, io.inbox.cu, str(session.agent.id), io.clock, lambda: session.stopped)
        _begin(session)
        early, said_early = None, None
        if self.history is None and not self.roles.escalated and settings.cu_prewarm is not None:
            early = await settings.cu_prewarm.claim(task)  # ADR 0076: done on the early transcript
            said_early = self._clause(settings.cu_prewarm) if early is None else None  # Release 2 item 2
        if early is not None:
            self.history, reply = early.history, early.reply
            self.state.shot, self.state.pointer = early.state.shot, early.state.pointer
            self.state.fence_tags = early.state.fence_tags
            self.prewarm_ms = max(1, early.head_start_ms)
            if early.ran is not None:  # ADR 0086: the opening steps already ran while the user spoke
                self.early_ms = early_act.adopt(self.state, early.state, early.ran)
                self.early_steps = self.state.steps
                first_at = early.ran.first_at
                if first_at is not None and early.stable_at:
                    self.partial_ms = max(1, int((first_at - early.stable_at) * 1000))
        elif self.history is None:
            if not self.reflexed and not self.roles.escalated:  # engine § 10.4: a simple command, no planner
                self.reflexed = True
                rest = early_clause.rest(task) if said_early is not None else task  # the part after it
                ended = await reflex.attempt(session, rest, io, settings, client, self.state,
                                             diag=getattr(progress, "diag", None),
                                             run=getattr(progress, "run", ""),
                                             vision_spend=self.roles.vision())  # fmt: skip
                if ended is not None:
                    return self._said(settings, ended)
            shot, _ = await capture(client, self.state)
            if session.stopped:
                return stopped_outcome(session.stop_switch.source)
            if shot is None:
                why = PRIVATE_WINDOW if self.state.refusal == "private_window" else CAPTURE_FAILED
                return Outcome(text.EXIT_TURN, stderr=f"{tag} {why}")
            self.history = self.provider.new_history(SYSTEM)
            ctx = shot.result.body.context
            added = self._added(session, settings)
            first = opening(task, ctx, session.tag)
            if said_early is not None:
                first = f"{first}\n\n{said_early}"
            if (pressed := self._pressed(session)) is not None:
                first = f"{first}\n\n{pressed}"
            if self.roles.escalated:
                first = f"{escalate.RECOVERY_NOTE}\n\n{first}"
            content = CuContent(text=f"{first}\n\n{added}" if added else first, image=image_of(shot.result))
        else:
            content = CuContent(results=self.pending, text=self._added(session, settings))
        if session.stopped:
            return stopped_outcome(session.stop_switch.source)
        runner = Runner(session, io, client, self.state, TurnId.new(), cap=settings.max_steps,
                        diag=getattr(progress, "diag", None), run=getattr(progress, "run", ""))  # fmt: skip
        runner.spoke = lambda: self._more(session, settings)  # ADR 0081: speech cancels a send countdown
        steps_before = self.state.steps - self.early_steps if early is not None else self.state.steps  # M7
        ran: list[CuResult] | None = None  # Release 2: a streamed reply's batch, run as its calls landed
        if early is None:
            content = withhold(content)  # plan.md § 9: no spoken card, code or password reaches the model
            try:
                if streamed.streams(self.provider):
                    got = await streamed.run(self.provider, self.history, content, runner)
                    if got is None:
                        return stopped_outcome(session.stop_switch.source)
                    reply, ran = got.reply, got.results
                    if not self.stream_call_ms and got.first_step_ms:
                        self.stream_call_ms, self.stream_step_ms = got.first_call_ms, got.first_step_ms
                else:
                    reply = await self.provider.step(self.history, content)
            except ProviderError:
                if progress is not None:
                    progress.steps += self.state.steps - steps_before
                return Outcome(text.EXIT_TURN, stderr=f"{tag} {PROVIDER_FAILED}")
        self.roles.spend().add(reply.usage, reply.model_ms)
        if session.stopped:
            return stopped_outcome(session.stop_switch.source)
        if reply.stop_reason == "refusal":
            return Finish(Verb.FAIL, "The model declined this task.")
        if any(ask.is_ask(c) for c in reply.calls):  # v0.2: the model asks the user to choose
            asked = ask.question(reply.calls[0]) if len(reply.calls) == 1 else None
            if asked is not None:
                return self._said(settings, Finish(Verb.ASK, asked))
        await heard.ready(session)  # ADR 0081: the asked read ran beside the screenshot and the model step
        batch, done = finish.split(reply.calls)
        if not batch:
            if self._more(session, settings):  # the user added to the task: it goes on
                self.pending = (finish.refused(done, finish.MORE),) if done is not None else ()
                return Again(ran=len(reply.calls))
            if self.state.unchanged is not None:  # ADR 0082: it ends right after a step that did nothing
                return self._said(settings, Finish(Verb.FAIL, unchanged.answer(self.state.unchanged)))
            said = finish.summary(done, reply.text) if done else reply.text.strip()
            return self._said(settings, Finish(Verb.DONE, said or None))
        if early is not None and early.ran is not None:  # ADR 0086: ran early; never run twice
            results = list(early.ran.results)
            runner.kinds, runner.posted = list(early.ran.kinds), early.ran.posted
        elif ran is not None:
            results = ran
        else:
            results = await self._batch(runner, batch)
        if progress is not None:  # the batch's own steps (a turn with none counts as one in run_loop: the
            progress.steps += self.state.steps - steps_before  # old `= state.steps` went negative after two)
        if session.stopped or self.state.stopped:
            return stopped_outcome(session.stop_switch.source)
        if any(r.text == unchanged.UNSURE for r in results):  # ADR 0082: an unconfirmed send ends the task
            return self._said(settings, Finish(Verb.FAIL, unchanged.UNSURE))  # (re-check: before a pause too)
        if self.state.paused:
            resumed = await self._yield(client, session, batch, results)
            if resumed is None:
                if session.stopped or self.state.stopped:
                    return stopped_outcome(session.stop_switch.source)
                return Outcome(text.EXIT_TURN, stderr=f"{tag} {PAUSED}")
            self.pending = resumed if done is None else (*resumed, finish.refused(done))
            if not task_loop.looping(session, settings):
                return Outcome(text.EXIT_OK)
            return Again(ran=len(reply.calls))
        if runner.capped:
            return Capped()
        looping = task_loop.looping(session, settings)
        more = self._more(session, settings)
        still = self.state.unchanged is not None  # ADR 0082: the last step changed nothing: never "done" yet
        if done is not None and looping and finish.honoured(results) and not more and not still:
            self.done_early = 1
            return self._said(settings, Finish(Verb.DONE, finish.summary(done, reply.text)))
        said = reply.text.strip() if isinstance(reply.text, str) else ""
        if (done is None and looping and not more and said and finish.honoured(results) and not still
                and batch_kinds.ends(runner.kinds) and not session.ctx.asked.needs_look):  # fmt: skip
            self.done_auto = 1  # ADR 0081 item 7: deterministic steps that all ran need no look
            return self._said(settings, Finish(Verb.DONE, finish.summary({}, said)))
        sent = send_hold.posted(session) > 0  # security pass M3: a task that sent is never handed over
        if looping and not sent and self.roles.after_batch(results, unchanged=still):  # ADR 0086: recovery
            self.provider, self.history, self.pending = self.roles.provider, None, ()
            _progressed(progress)  # the recovery model gets its own no-progress budget
            return Again(ran=len(reply.calls))
        began = time.monotonic()
        settled = list(await self._settle(client, session, batch, results, posted=runner.posted))
        self.settle_ms += int((time.monotonic() - began) * 1000)
        if runner.posted and not any(r.is_error for r in results) and self.state.unchanged is None:
            _progressed(
                progress
            )  # ADR 0086: every step ran and the screen moved: progress (run_loop's trail)
        if done is not None:
            why = finish.MORE if more else unchanged.NOT_ENDED if still else finish.NOT_DONE
            settled.append(finish.refused(done, why))
        self.pending = tuple(settled)
        if not looping:
            return Outcome(text.EXIT_OK)
        return Again(ran=len(reply.calls))

    def _clause(self, prewarm: Any) -> str | None:
        """Release 2 item 2: the opening clause that ran while the user spoke (hc.cu.early_clause): its steps
        are the task's (never run again) and the first turn says what they were."""
        take = getattr(prewarm, "take_note", None)
        got = take() if callable(take) else None
        if got is None:
            return None
        self.early_ms = early_act.adopt(self.state, got.state, got.ran)
        self.early_steps = self.state.steps
        self.partial_ms = got.partial_ms()
        return str(got.note())

    def _pressed(self, session: Any) -> str | None:
        """Seam review M(d): a reflex or vision press already ran and handed over unconfirmed: say so (once),
        what was pressed fenced as screen data, so the planner looks before pressing it again."""
        got, self.state.pressed = self.state.pressed, None
        if got is None:
            return None
        what, how, outcome = got
        seen = "the outcome was uncertain" if outcome == "uncertain" else "it had no visible effect"
        where = "on the page" if how == "map" else "at the point found for it in a screenshot"
        return (
            f"Before this screenshot I already pressed this once {where}; {seen}. Look at the screenshot "
            "before pressing it again:\n" + fence("screen", what[:160], tag=session.tag)
        )

    @staticmethod
    def _more(session: Any, settings: Any) -> bool:
        """task-stream: follow-ups are queued and this task loops (Live): it doesn't end yet."""
        queued = getattr(settings, "follow_ups", None)
        return queued is not None and queued.pending and task_loop.looping(session, settings)

    @staticmethod
    def _added(session: Any, settings: Any) -> str | None:
        """task-stream: the queued follow-ups as this turn's user text (Live only; they're then joined)."""
        queued = getattr(settings, "follow_ups", None)
        if queued is None or not task_loop.looping(session, settings):
            return None
        said = queued.take()
        heard.add(session, *said)  # ADR 0081: follow-ups are the user's words too (GateContext.asked)
        note = follow.note(said)
        if note and withheld.has(note):  # plan.md § 9: withheld before the call (withhold), and said so
            return f"{withheld.scrub(note)}\n\n{withheld.NOTE}"
        return note

    @staticmethod
    def _said(settings: Any, end: Finish) -> Finish:
        """The task's final sentence, kept for a follow-up that arrives just after it ended."""
        queued = getattr(settings, "follow_ups", None)
        if queued is not None:
            queued.summary = end.text
        return end

    async def _batch(self, runner: Runner, batch: tuple[dict[str, Any], ...]) -> list[CuResult]:
        results: list[CuResult] = []
        failed = False
        for call in batch:
            toolset = TOOLSET if call.get("toolset_name") == TOOLSET else None
            if failed or runner.session.stopped:
                results.append(CuResult(str(call.get("id", "")), toolset, text=HALT, is_error=True))
                continue
            if ask.is_ask(call):
                got = ask.refused(call)
            elif finish.is_finish(call):
                got = finish.refused(call, finish.NOT_LAST)
            else:
                got = await runner.run(call)
            results.append(got)
            failed = got.is_error
        return results

    async def _yield(self, client: CuClient, session: Any, batch: tuple[dict[str, Any], ...],
                     results: list[CuResult]) -> tuple[CuResult, ...] | None:  # fmt: skip
        """ADR 0076: the user is using the Mac. Show the pause, wait until they stop (1.5 s idle), then the
        results with a fresh look; None on a stop or a pause too long."""
        acts, agent = session.acts, str(session.agent.id)
        if acts is not None:
            acts.emit(yield_wait.yield_record(agent, self._app(session)))
            overlay = getattr(acts, "overlay", None)
            if overlay is not None:
                overlay.state.noticed(agent, labels.label(session.agent.name, labels.PAUSED))
        idle = await yield_wait.until_idle(client.replies, lambda: session.stopped or self.state.stopped)
        if not idle:
            return None
        self.state.paused = False
        return await self._settle(client, session, batch, results, posted=1, resumed=True)

    @staticmethod
    def _app(session: Any) -> str:
        bundle = getattr(getattr(session, "target", None), "bundle_id", None)
        return bundle if isinstance(bundle, str) and bundle else "unknown"

    async def _settle(self, client: CuClient, session: Any, batch: tuple[dict[str, Any], ...],
                      results: list[CuResult], *, posted: int,
                      resumed: bool = False) -> tuple[CuResult, ...]:  # fmt: skip
        """After a batch that posted input, the last result that ran (never a halt answer, whose text is the
        docs' exact sentence) carries a fresh look, or `Screen unchanged.`, and fresh context. After a pause
        (`resumed`) the fresh look always comes, with a line saying the user used the Mac meanwhile."""
        ran = [i for i, r in enumerate(results) if r.text != HALT]
        if not ran or (not resumed and (not posted or batch[-1].get("name") == "screenshot")):
            return tuple(results)
        shot, changed = await capture(client, self.state)
        index = ran[-1]
        last = results[index]
        if shot is None:
            return tuple(results)
        note = context_block(shot.result.body.context, session.tag)
        if changed and posted == 1:  # ADR 0082: the one step's effect showed up on screen after all
            self.state.unchanged = None
        if not changed:
            note = f"{calls.UNCHANGED}\n{note}"
        if self.state.unchanged is not None:
            note = f"{unchanged.NOTE}\n{note}"
        if resumed:
            note = f"{RESUMED}\n{note}"
        body = f"{last.text}\n{note}" if last.text else note
        image = image_of(shot.result) if changed else None
        results[index] = CuResult(last.tool_id, last.toolset, text=body, image=image, is_error=last.is_error)
        return tuple(results)

    def finish(self, session: Any, io: Any, progress: Any) -> None:
        """The task's cost line and the steps log's `cu_end` (integers only)."""
        tag = text.who(session.agent.name, session.target.name)
        for line in self.roles.lines():
            io.out(f"{tag} {line}")
        log = getattr(progress, "diag", None)
        if log is None:
            return
        counts = {**self.roles.counts(), "steps": self.state.steps,
                  "first_action_ms": self.state.first_action_ms or 0,
                  "task_ms": int((time.monotonic() - self.state.started) * 1000),
                  "prewarm_ms": self.prewarm_ms, "screen_ms": self.state.screen_ms,
                  "screens": self.state.screens, "settle_ms": self.settle_ms, "gate_ms": self.state.gate_ms,
                  "done_early": self.done_early, "done_auto": self.done_auto, "early_ms": self.early_ms,
                  "early_steps": self.early_steps, "stream_call_ms": self.stream_call_ms,
                  "stream_step_ms": self.stream_step_ms, "partial_action_ms": self.partial_ms}  # fmt: skip
        log.cu_end(
            agent=session.agent.id, run=getattr(progress, "run", ""), counts=counts, role=self.roles.role
        )


def _progressed(progress: Any) -> None:
    """The run loop's no-progress trail never sees computer-use steps (no line verbs, never `verified`), so
    it ended every task after 3 continuation turns; a batch that moved the screen resets it."""
    trail = getattr(progress, "trail", None)
    if trail is not None:
        trail.moved()


def _begin(session: Any) -> None:
    """The turn's mode (Live only when armed; Session.begin_turn is the one place Live is set). The AX table
    is empty: the computer-use path never acts on element refs."""
    table = ElementTable(gen=0, app_name=session.target.name, window_title=None, has_window=True, reach="ok",
                         capability="ax")  # fmt: skip
    session.begin_turn(table, frozenset(), pid=None, language=None)


async def run(session: Any, task: str, io: Any, settings: Any) -> Any:
    """One task on the computer-use path: `run_loop.turns` over `CuTask.turn`, then its cost line, record."""
    from hc.session import run_loop  # run_loop imports the session package; late, like run_once's turn

    cu = CuTask(settings.cu_provider)
    progress: list[Any] = []

    async def turn(*args: Any, **kwargs: Any) -> Any:
        if kwargs.get("progress") is not None and not progress:
            progress.append(kwargs["progress"])
        return await cu.turn(*args, **kwargs)

    try:
        return await run_loop.turns(session, task, io, settings, turn)
    finally:
        cu.finish(session, io, progress[0] if progress else None)
