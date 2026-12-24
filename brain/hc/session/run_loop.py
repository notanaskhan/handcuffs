"""The planner turns of one task (F068, docs/sprints/F068.md; moved out of run_once.py, which keeps the turn).

Turn after turn until one ends the task:
- F050 stale (at most MAX_STALE_REPLANS per run) and F067 failed / declined / changed (at most
  MAX_STEP_RETRIES per step, then paused) re-plan from a fresh observation with one fixed note;
- F193: a launch moves the task (or `Same`); bouncing between apps pauses;
- F068 (Live only, `task_loop.looping`): a turn that ended plans again (`Again`, a fixed integers-only note);
  `done` / `fail` end the task with its end line and record (hc.session.task_end); `ask` shows the question
  and waits for the answer through `TurnIO.ask` (none: the task pauses), then plans from a fresh look with the
  answer in the task; the step cap (`RunSettings.max_steps`, every input step and each turn with none)
  ends it partly done. The cap replaced F067's interim planner-turn cap, in both modes.
A stop or a replacement wins over every re-plan, pause, answer and cap. The caller (`run_turn`) releases the
claims and brings home back on every return, so every end here ends cleanly.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from hc.core.action import Verb
from hc.session import diagnose, retarget, task_end, task_loop, verify_step
from hc.session import run_text as text
from hc.session.observe_once import Outcome
from hc.session.progress_watch import NO_ACTIONS_NOTE, NO_ACTIONS_SAID, NO_PROGRESS_SAID, Stop
from hc.session.replan import MAX_STALE_REPLANS, Progress, Retry, Stale, Why
from hc.session.retarget_text import couldnt_open_line, switching_paused
from hc.session.session import Session
from hc.session.stop import stopped_outcome
from hc.session.task_end import End
from hc.session.task_loop import Again, Capped, Finish
from hc.session.turn_parts import RunSettings, TurnIO, replan_note
from hc.telemetry import steps_log

Turn = Callable[..., Awaitable[Any]]
MAX_TRANSIENTS = 2  # web-act: transient re-plans per task


def _stopped(session: Session) -> Outcome:
    return stopped_outcome(session.stop_switch.source)


def _tag(session: Session) -> str:
    return text.who(session.agent.name, session.target.name)


async def turns(session: Session, task: str, io: TurnIO, settings: RunSettings, turn: Turn) -> Outcome:
    progress = Progress(visits=[session.target.bundle_id.casefold()])
    progress.diag, progress.run = steps_log.beside(io.timing), steps_log.new_run()  # web-act
    code = text.EXIT_TURN
    try:
        got = await _turns(session, task, io, settings, turn, progress)
        code = got.code
        return got
    finally:
        diagnose.end(session, progress, code)


async def _turns(session: Session, task: str, io: TurnIO, settings: RunSettings, turn: Turn,
                 progress: Progress) -> Outcome:  # fmt: skip
    notes: tuple[str, ...] = ()
    session.outcomes.begin_run()
    try:
        while True:
            progress.turns += 1
            progress.names[session.target.bundle_id.casefold()] = session.target.name
            before = progress.steps
            got = await turn(session, task, io, settings, notes=notes, progress=progress)
            tag = _tag(session)
            if isinstance(got, Outcome):
                return got
            if session.stopped:  # a stop or a replacement wins over every re-plan, pause, answer and cap
                return _stopped(session)
            if session.replaced:
                return Outcome(text.EXIT_TURN)
            if isinstance(got, retarget.Move | retarget.Same):  # F193: the task follows the app (D3, D4)
                moved = await retarget.move(session, io, got, progress)
                if session.stopped or moved is None:
                    return _stopped(session)
                if isinstance(moved, Outcome):
                    return moved
                tag = _tag(session)
                if retarget.bounces(progress.visits):  # D4a: no switch cap, but bouncing pauses and asks
                    io.err(switching_paused(tag))
                    io.out(text.paused_record(str(session.agent.id), progress.work + 1,
                                              len(progress.visits) - 1, Why.SWITCHING.value))  # fmt: skip
                    return Outcome(text.EXIT_TURN)
                if _capped(progress, settings):
                    return _cap(session, io, tag, progress)
                session.end_turn()
                progress.trail.moved()
                notes = (moved,)
                continue
            if isinstance(got, Capped):
                return _cap(session, io, tag, progress)
            if isinstance(got, retarget.GaveUpLaunch):  # chrome-task: the same app failed to open before
                io.err(couldnt_open_line(tag, got.name, got.bundle_id))
                task_end.finish(session, io, tag, progress, End.COULD_NOT)
                return Outcome(text.EXIT_TURN)
            if isinstance(got, Finish):
                if got.verb is not Verb.ASK:
                    return _finish(session, io, tag, progress, got)
                if progress.steps == before:
                    progress.steps += 1
                answer = await _ask(io, tag, got)
                if session.stopped:
                    return _stopped(session)
                if session.replaced:
                    return Outcome(text.EXIT_TURN)
                if answer is None:
                    io.err(f"{tag} {task_end.PAUSED_ASK}")
                    task_end.finish(session, io, tag, progress, End.PAUSED)
                    return Outcome(text.EXIT_TURN)
                task = task_loop.answered(task, answer)
                notes = (task_loop.ANSWER_NOTE,)
            elif isinstance(got, Again):
                ran = progress.steps - before
                progress.steps += ran == 0  # a turn with no step counts as one
                left = max(0, settings.max_steps - progress.steps)
                watched = progress.trail.end_turn(ran=got.ran, noise=got.noise)  # web-act: loops end
                if watched in (Stop.NO_PROGRESS, Stop.NO_ACTIONS):
                    said = NO_PROGRESS_SAID if watched is Stop.NO_PROGRESS else NO_ACTIONS_SAID
                    task_end.finish(session, io, tag, progress, End.COULD_NOT, said=said)
                    progress.ended = watched.value
                    return Outcome(text.EXIT_TURN)
                if watched is Stop.RETRY_NO_ACTIONS:
                    diagnose.replan(session, progress, "no_actions")
                    notes = (NO_ACTIONS_NOTE,)
                else:
                    notes = _with_trail(task_loop.again_note(ran, progress.verified, left), progress)
            else:
                replan = _replan(session, io, tag, got, progress, settings)
                if isinstance(replan, Outcome):
                    return replan
                diagnose.replan(session, progress, "stale" if isinstance(got, Stale) else got.why.value)
                outdated = isinstance(got, Stale) or got.why is Why.CHANGED  # F067 bounds failures itself
                if outdated and progress.trail.end_turn(ran=1, noise=0) is Stop.NO_PROGRESS:  # web-act
                    task_end.finish(session, io, tag, progress, End.COULD_NOT, said=NO_PROGRESS_SAID)
                    progress.ended = Stop.NO_PROGRESS.value
                    return Outcome(text.EXIT_TURN)
                notes = _with_trail(replan[0], progress, *replan[1:])
            if _capped(progress, settings):
                return _cap(session, io, tag, progress)
            session.end_turn()  # nothing of the ended turn (tickets, outbox, resolver, barrier) goes on
    finally:  # F061: one summary per run, on every return path (cancel and internal error included)
        verify_step.run_summary(session, io, _tag(session))


def _replan(session: Session, io: TurnIO, tag: str, got: Stale | Retry, progress: Progress,
            settings: RunSettings) -> tuple[str, ...] | Outcome:  # fmt: skip
    tries = 0 if isinstance(got, Stale) else progress.fail()
    if isinstance(got, Retry) and got.why is Why.NOT_OPENED and got.launched:  # chrome-task
        progress.failed_launches[got.launched.casefold()] = got.app_name or got.launched
    stuck = progress.verified == progress.stale_at  # web-act: the cap counts re-plans since verified progress
    if isinstance(got, Stale) and got.transient:  # web-act: maybe the user took over: never fight them
        if not _transient_ok(session, progress, got.transient):
            io.err(f"{tag} {text.TRANSIENT_AGAIN}")
            return Outcome(text.EXIT_TURN)
        progress.transients += 1
    if isinstance(got, Stale) and stuck and progress.replans >= MAX_STALE_REPLANS:
        io.err(f"{tag} {text.REPLAN_CAP}")
        return Outcome(text.EXIT_TURN)
    if isinstance(got, Retry) and progress.pauses(got, tries):  # F067: pause
        io.err(f"{tag} {text.paused(progress.verified + 1, tries, got.why.value)}")
        io.out(text.paused_record(str(session.agent.id), progress.verified + 1, tries, got.why.value))
        return Outcome(text.EXIT_TURN)
    if _capped(progress, settings):
        return _cap(session, io, tag, progress)
    hint = (got.hint,) if isinstance(got, Retry) and got.hint else ()  # pointer-click: a fixed second note
    return (replan_note(session, io, tag, got, tries, progress), *hint)


def _transient_ok(session: Session, progress: Progress, kind: str) -> bool:
    """web-act (security pass HIGH: a user takeover reaches the brain only as `focus_changed`): a transient
    refusal re-plans only when it was most likely the agent's own doing: no takeover recorded (a hold left
    alone because the user moved), at most MAX_TRANSIENTS per task (never re-armed), and for a client refusal
    the step just before was a launch or a shortcut `keys` (they move the front app or the focus)."""
    if progress.transients >= MAX_TRANSIENTS or session.focus.last_back == ("left_alone", "user_moved"):
        return False
    return kind == "wait" or progress.trail.self_moved()


def _with_trail(note: str, progress: Progress, *more: str) -> tuple[str, ...]:
    """web-act: the turn's fixed note (pointer-click: and its fixed hints), then the steps already run (closed
    vocabulary, progress_watch)."""
    trail = progress.trail.note()
    return (note, *more) if trail is None else (note, *more, trail)


def _capped(progress: Progress, settings: RunSettings) -> bool:
    return progress.steps >= settings.max_steps


def _cap(session: Session, io: TurnIO, tag: str, progress: Progress) -> Outcome:
    task_end.finish(session, io, tag, progress, End.PARTLY, capped=progress.steps)
    progress.ended = "capped"
    return Outcome(text.EXIT_TURN)


def _finish(session: Session, io: TurnIO, tag: str, progress: Progress, got: Finish) -> Outcome:
    if got.verb is Verb.FAIL:
        task_end.finish(session, io, tag, progress, End.COULD_NOT, said=got.text)
        progress.ended = End.COULD_NOT.value
        return Outcome(text.EXIT_TURN)
    end = task_end.verdict(session.outcomes.run_records(str(session.agent.id)))
    task_end.finish(session, io, tag, progress, end, said=got.text)
    progress.ended = end.value
    return Outcome(text.EXIT_OK)


async def _ask(io: TurnIO, tag: str, got: Finish) -> str | None:
    """Show the question (a gate-denied one isn't shown and gets no answer), then wait for the answer."""
    if got.text is None:
        return None
    io.out(f"{tag} asks: {task_loop.shown(got.text)}")
    asked = getattr(io, "asked", None)
    if callable(asked):
        asked(task_loop.shown(got.text))  # v0.2: the app's question line (result needs_answer); never logged
    return await task_loop.wait_for_answer(io, got.text)
