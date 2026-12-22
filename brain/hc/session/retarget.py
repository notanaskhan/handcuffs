"""The task follows the app (F193, docs/sprints/F193.md, ADR 0061 decisions 5-7).

After a launch the client verified (armed Live), or a Rehearsal launch of an app already running in the
task's catalog snapshot, the task moves to that app:
- `decide` (D1): the sent act's bundle id must equal the gate's resolved id (Dispatched.launch_bundle_id);
  nothing is re-resolved. The current app is `Same` (a note, no claim churn); Rehearsal stops with a fixed
  line when the app isn't running or would need the user's OK.
- `move` (D3): claim the new app before releasing the old one (a conflict changes nothing), end the old
  app's hold, release the old claim, then `Session.retarget_to`; a stop is checked between every step. It
  never builds an Action, a ticket or an act: every later action comes from the planner through `submit`.
- `arrived` (D3a, D10): the first observation of the new app; a cold launch (not running in the snapshot)
  settles with bounded, stop-checked re-observes while the app has no window yet; one `retarget` span.
- `bounces` (D4a): A/B switching with no other work pauses the run.
- `not_opened` (D5): a launch that didn't open re-plans with a fixed note (two bundle ids, closed enums).
"""

import asyncio
import contextlib
from dataclasses import dataclass
from typing import Any

from hc.act.dispatcher import INPUT_VERBS, Dispatched
from hc.core.action import Action, Verb
from hc.core.claims import ClaimConflict, ClaimError
from hc.core.refs import AppRef
from hc.safety.gate import GateDecision, Mode
from hc.safety.gate import Outcome as GateOutcome
from hc.safety.hard_deny import launch_catalog, launch_target
from hc.session import run_text as text
from hc.session.observe_once import Outcome
from hc.session.outcome import StepOutcome
from hc.session.replan import Progress, Retry, Why
from hc.session.retarget_text import (
    BAD_BUNDLE,
    already_in,
    bundle_ok,
    did_not_open,
    didnt_open_line,
    now_in,
    rehearsal_needs_ok,
    rehearsal_not_running,
)
from hc.session.session import Session
from hc.session.session_focus import release_bounded
from hc.session.stop import stopped_outcome

SETTLE_EVERY_MS = 200
SETTLE_MAX_MS = 2000
SETTLING = frozenset({"off_space", "not_running"})  # a cold app with no window yet (ReachCheck)
PRIVATE_STAYS = "hc: Private mode stays in its one app; the task stopped here."
sleep = asyncio.sleep  # tests replace it (fake clock)


@dataclass(frozen=True, slots=True)
class Move:
    bundle_id: str
    name: str | None
    cold: bool  # not running in the task's catalog snapshot: the first observe may settle (D3a)
    start_ns: int  # the launch's result (Live) or decision (Rehearsal) arrived: the span's start


@dataclass(frozen=True, slots=True)
class Same:
    bundle_id: str
    name: str | None


@dataclass(frozen=True, slots=True)
class Arriving:
    """Set on `Progress.moving` by a move; `arrived` takes it at the new app's first observation."""

    from_app: str
    bundle_id: str
    cold: bool
    start_ns: int


def _fold(bundle_id: str) -> str:
    return bundle_id.casefold()


def _entry(session: Session, bundle_id: str) -> Any:
    found = launch_catalog(session.ctx).by_bundle_fold(bundle_id)
    return next((app for app in found if _fold(app.bundle_id) == _fold(bundle_id)), None)


def _end(code: int, line: str) -> Outcome:
    return Outcome(code, stderr=line)


def decide(session: Session, io: Any, tag: str, done: Dispatched, action: Action) -> Move | Same | Outcome:
    """D1: where an allowed (not denied) launch takes the task. Every other launch ends the task as F192."""
    decision, gate_id = done.decision, done.launch_bundle_id
    if done.sent:
        act = done.act
        bound = act is not None and act.body.action_id == str(action.id) and act.agent == str(action.agent.id)
        if not bound or done.status != "verified":
            return Outcome(text.EXIT_TURN)
        sent_id = getattr(act.body.args, "bundle_id", None) if act is not None else None
        if not bundle_ok(sent_id) or not bundle_ok(gate_id) or _fold(str(sent_id)) != _fold(str(gate_id)):
            return _end(text.EXIT_TURN, BAD_BUNDLE)  # fail closed: the dispatcher sent another app
        bundle = str(sent_id)
    elif (type(decision) is GateDecision and decision.mode is Mode.REHEARSAL
          and decision.outcome is GateOutcome.REHEARSE and done.event == "planned"):  # fmt: skip
        if not bundle_ok(gate_id):
            return _end(text.EXIT_TURN, BAD_BUNDLE)
        bundle = str(gate_id)
    else:
        return Outcome(text.EXIT_OK)  # held (Live not ready) or anything else: the task ends (F192 D9)
    entry = _entry(session, bundle)
    name = entry.name if entry is not None else None
    if _fold(bundle) == _fold(session.target.bundle_id):
        return Same(bundle, name or session.target.name)
    if not done.sent:  # Rehearsal: only a would-allow launch of a running app moves (D1)
        assert isinstance(decision, GateDecision)
        if decision.would is not GateOutcome.ALLOW:
            io.out(rehearsal_needs_ok(tag, name, bundle))
            return Outcome(text.EXIT_OK)
        if entry is None or not entry.pids:
            io.out(rehearsal_not_running(tag, name, bundle))
            return Outcome(text.EXIT_OK)
    cold = entry is None or not entry.pids
    return Move(bundle, name, cold, io.clock.monotonic_ns())


def not_opened(session: Session, io: Any, tag: str, done: Dispatched, step: int,
               outcome: StepOutcome) -> Retry | Outcome:  # fmt: skip
    """D5: a re-plannable launch failure: the user's fixed line and the planner's fixed note."""
    bundle, current = done.launch_bundle_id, session.target.bundle_id
    if not bundle_ok(bundle) or not bundle_ok(current):
        return _end(text.EXIT_TURN, BAD_BUNDLE)
    entry = _entry(session, str(bundle))
    name = entry.name if entry is not None else None
    io.out(didnt_open_line(tag, name, str(bundle), session.target.name))
    missed = did_not_open(str(bundle), str(done.status), done.reason, current)
    return Retry(step, Why.NOT_OPENED, outcome, missed=missed, launched=str(bundle), app_name=name)


@dataclass(frozen=True, slots=True)
class GaveUpLaunch:
    """chrome-task: the planner launched an app that already failed to open in this task: the task ends."""

    bundle_id: str
    name: str


def failed_before(session: Session, progress: Progress, action: Action) -> GaveUpLaunch | None:
    """A launch whose app (resolved exactly as the gate does) already failed to open in this task. Only ever
    ends the task before the gate; it never lets anything through."""
    if action.verb is not Verb.LAUNCH or not progress.failed_launches:
        return None
    try:
        bundle, _ = launch_target(action, session.ctx)
    except Exception:
        return None
    if bundle is None or bundle.casefold() not in progress.failed_launches:
        return None
    return GaveUpLaunch(bundle, progress.failed_launches[bundle.casefold()])


async def move(session: Session, io: Any, got: Move | Same, progress: Progress) -> str | Outcome:
    """D3: the next turn's one note, or the run's outcome (claim conflict, stop, Private mode)."""
    if isinstance(got, Same):
        progress.visits.append(_fold(session.target.bundle_id))  # a revisit by definition (D4a)
        return already_in(got.name, got.bundle_id)
    if session.private_app is not None:  # D7: belt and braces (F192 resolves only the private app)
        return _end(text.EXIT_TURN, PRIVATE_STAYS)
    old = session.target
    new = AppRef(bundle_id=got.bundle_id, pid=None, name=got.name or got.bundle_id)
    try:
        session.claims.claim(session.agent, new)  # claim first: a conflict changes nothing
    except ClaimConflict:
        return _end(text.EXIT_CLAIM, text.CLAIM_CONFLICT)
    session.claimed.add(_fold(new.bundle_id))
    if session.stopped:
        return stopped_outcome(session.stop_switch.source)
    await release_bounded(session.focus, session.acts, out=io.out, clock=io.clock, timing=io.timing)
    if session.stopped:
        return stopped_outcome(session.stop_switch.source)
    with contextlib.suppress(ClaimError):
        session.claims.release(session.agent, old.bundle_id)
    session.claimed.discard(_fold(old.bundle_id))
    if session.stopped:
        return stopped_outcome(session.stop_switch.source)
    session.retarget_to(new)
    if session.on_retarget is not None:
        with contextlib.suppress(Exception):  # the task bar's line never stops the task
            session.on_retarget(new)
    progress.moves += 1
    progress.visits.append(_fold(new.bundle_id))
    progress.moving = Arriving(old.bundle_id, new.bundle_id, got.cold, got.start_ns)
    return now_in(got.name, got.bundle_id)


async def arrived(session: Session, io: Any, progress: Progress, got: Any, refetch: Any) -> Any:
    """D3a + D10: the new app's first observation, after a bounded settle for a cold launch."""
    moving, progress.moving = progress.moving, None
    if not isinstance(moving, Arriving):
        return got
    if moving.cold:
        for _ in range(SETTLE_MAX_MS // SETTLE_EVERY_MS):
            if isinstance(got, Outcome) or got[0].body.reach not in SETTLING:
                break
            await sleep(SETTLE_EVERY_MS / 1000)
            if session.stopped:
                got = stopped_outcome(session.stop_switch.source)
                break
            got = await refetch()
    outcome = "stopped" if session.stopped else "error" if isinstance(got, Outcome) else "ok"
    if io.timing is not None:
        with contextlib.suppress(Exception):
            io.timing.span(agent=session.agent.id, span="retarget",
                           ms=max(0, io.clock.monotonic_ns() - moving.start_ns) / 1e6, app=moving.bundle_id,
                           from_app=moving.from_app, outcome=outcome)  # fmt: skip
    return got


def is_work(action: Action, done: Dispatched) -> bool:
    """D4a: a verified (Live) or planned (Rehearsal) input step that isn't a launch."""
    if action.verb is Verb.LAUNCH or action.verb not in INPUT_VERBS:
        return False
    return done.status == "verified" or (not done.sent and done.event == "planned")


def bounces(visits: list[str]) -> bool:
    """D4a: at least 3 moves since the last work and at least one of them back to an app already visited."""
    return len(visits) - 1 >= 3 and len(set(visits)) < len(visits)
