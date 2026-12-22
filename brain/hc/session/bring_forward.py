"""The bring-forward step of `hc run` (F053, ADR 0037; plan § 5.1 step 2; the F048 path `bring_forward`).

Called by `run_once._turn` when the turn's first observation says the app isn't reachable but is running
(`REACHABLE`: off_stage; since reach-any (ADR 0070) also off_space, minimized and fullscreen; the client
decides from its own fresh check whether to unhide, un-minimize or reopen the app first, or to fix it in
place when it is already in front), at most once per app per task:
1. no verified pid, or a bring-forward already tried this task -> the off-stage line, exit 4 (never fights the
   user: an app that left the stage again was moved by them);
2. the turn begins on the off-stage view (empty table, verified pid: the one Live-mode site stays
   `Session.begin_turn`); `focus_action` (the only scope that builds a `bring_forward` Action) goes through
   `Session.submit`: lock, input hold, stop, Private mode, the gate (FocusChangeStage, Q11 toggle), the
   dispatcher (one bring_forward ticket) and the ActSender (disclosure before the write, the wait, the span);
3. a toggle-on decision gets F183's card first; after it the post-card re-check (step_check.focus_verdict)
   either goes on, finds the app already on screen (nothing sent) or refuses;
4. the answer: `ok` -> counted, the hold recorded (home comes back at the turn's end, session_focus), a fresh
   observation for the turn; anything else -> one fixed line and the run ends (4, 11 or 15).
`home_bundle_id` is never read here.
"""

from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

from hc.core.action import Action, Verb
from hc.core.ids import ActionId, TurnId
from hc.core.refs import AppRef
from hc.observe.table import ElementTable
from hc.safety.focus_moved import FOCUS_MOVED
from hc.session import observe_text
from hc.session import run_text as text
from hc.session.live_confirm import Declined, Halted
from hc.session.observe_once import Outcome, Target
from hc.session.session import Session
from hc.session.session_focus import Hold
from hc.session.step_check import StepObserve
from hc.session.stop import stopped_outcome
from hc.wire.observe import ObservationBody

Fresh = Callable[[], Awaitable[Any]]  # one fresh turn observation: (Observation, ms) or an Outcome
REACHABLE = frozenset({"off_stage", "off_space", "minimized", "fullscreen"})  # never not_running


def focus_action(session: Session, pid: int, target: Target) -> Action:
    """The runtime-only focus-change action (never parsed from a planner line)."""
    app = AppRef(bundle_id=target.bundle_id, pid=pid, name=target.name)
    return Action(id=ActionId.new(), agent=session.agent, app=app, verb=Verb.BRING_FORWARD, turn=TurnId.new(),
                  line_no=1)  # fmt: skip


def _pid(pid: object) -> int | None:
    return pid if type(pid) is int and 1 <= pid <= 2147483647 else None


async def step(session: Session, io: Any, body: ObservationBody, target: Target, *, reobserve: StepObserve,
               fresh: Fresh) -> Any:  # fmt: skip
    """The fresh observation to plan on, `(Observation, ms)`, or the run's Outcome."""
    reach = Outcome(observe_text.EXIT_UNREACHABLE, stderr=observe_text.reach_line(body.reach, target.name))
    pid = _pid(body.app.pid)
    if session.focus.tried(target.bundle_id) or pid is None or body.app.bundle_id != target.bundle_id:
        return reach
    session.focus.tried_apps.add(target.bundle_id.casefold())  # F193 D3: one per app per task
    table = replace(ElementTable.from_observation(body), app_name=target.name)
    session.begin_turn(table, frozenset(), pid=pid, language=None)
    session.steps.observe = reobserve
    action = focus_action(session, pid, target)
    done = await session.submit(action)
    if io.confirm is not None and io.confirm.wants(done, action):
        got = await io.confirm.resolve(action, done)
        if isinstance(got, Halted) or session.stopped:
            return stopped_outcome(session.stop_switch.source)
        if isinstance(got, Declined):
            return Outcome(observe_text.EXIT_UNREACHABLE, stderr=text.bf_line(text.BF_DECLINED, target.name))
        done = got
        if session.focus.not_needed:  # the post-card re-check saw it on screen: nothing was sent
            return await fresh()
        if session.replan is not None:
            why = text.FOCUS_MOVED if session.replan == FOCUS_MOVED else text.RECHECK_FAILED
            return Outcome(text.EXIT_TURN, stderr=f"{text.who(session.agent.name, target.name)} {why}")
    if session.stopped:
        return stopped_outcome(session.stop_switch.source)
    if done.event != "ready" or not done.sent:  # Rehearsal, held, denied or not sent: nothing came forward
        return reach
    return await _answered(session, io, done, action, target, fresh, code=body.reach)


MAX_REBRINGS = 2  # per task: a card's Yes after a hold may bring the app back, a bounded number of times


async def rebring(session: Session, io: Any, target: Target, *, refuse: bool = False) -> bool:
    """Security review L5b: after a card's Yes, put the app back in front through the gate (a fresh focus
    decision, its own bring_forward ticket and disclosure) before the confirmed act re-checks. Any other
    outcome is one clear line and False: nothing is done."""
    focus, pid = session.focus, session.turn_pid
    capped = focus.rebrings >= MAX_REBRINGS and not focus.for_input  # interact: input_front has its own cap
    if refuse or capped or pid is None:  # refuse: the user moved away (re-check LOW)
        io.err(text.bf_line(text.BF_NOT_BACK, target.name))
        return False
    focus.rebrings += not focus.for_input
    action = focus_action(session, pid, target)
    done = await session.submit(action)
    if focus.not_needed:  # the re-check saw it in front already: nothing was sent, nothing to hold
        focus.not_needed = False
        return True
    if done.event != "ready" or not done.sent or done.status != "ok":
        if done.sent:
            focus.count.add(session.agent.id, target.bundle_id, return_us=done.return_us)
        io.err(text.bf_line(text.BF_NOT_BACK, target.name))
        return False
    focus.count.add(session.agent.id, target.bundle_id, return_us=done.return_us)
    focus.hold = Hold(agent=str(action.agent.id), action_id=str(action.id), app_name=target.name,
                      bundle_id=target.bundle_id, since_ns=io.clock.monotonic_ns())  # fmt: skip
    io.out(text.bf_line(text.BF_OK, target.name))
    return True


async def _answered(session: Session, io: Any, done: Any, action: Action, target: Target, fresh: Fresh, *,
                    code: str = "off_stage") -> Any:  # fmt: skip
    session.focus.count.add(session.agent.id, target.bundle_id, return_us=done.return_us)
    status, reason, name = done.status, done.reason, target.name
    if status == "ok":
        session.focus.hold = Hold(agent=str(action.agent.id), action_id=str(action.id), app_name=name,
                                  bundle_id=target.bundle_id, since_ns=io.clock.monotonic_ns())  # fmt: skip
        io.out(text.bf_line(text.BF_OK, name))
        return await fresh()
    if status == "stopped" or session.stopped:
        return stopped_outcome(session.stop_switch.source) if session.stopped else Outcome(
            text.EXIT_STOPPED, stderr=text.bf_line(text.BF_STOPPED, name))  # fmt: skip
    if status == "no_answer":
        return Outcome(text.EXIT_TURN, stderr=text.bf_line(text.BF_NO_ANSWER, name))
    if status == "refused" and reason == "focus_changed":
        line = text.BF_USER_SWITCHED
    elif status == "timeout" and code == "off_space":  # reach-any: asked to reopen, no window came
        return Outcome(text.EXIT_NO_WINDOW, stderr=text.bf_line(text.BF_NO_WINDOW, name))
    elif status == "timeout":
        line = text.BF_TIMEOUT
    elif status == "failed" and reason is None:
        line = text.BF_NOT_ACTIVATED
    else:
        line = text.BF_REFUSED
    return Outcome(observe_text.EXIT_UNREACHABLE, stderr=text.bf_line(line, name, reason))
