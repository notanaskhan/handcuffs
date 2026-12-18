"""Settling each sent act into a step outcome, and the run summary (F061, ADR 0047; docs/sprints/F061.md
D2-D5, D8, Rev 2 § 11.3, 11.6-11.12).

`run_once` calls `settle` once per submitted action (and on the confirm path, before any
return), and `run_summary` from a `finally` around its turn loop. `settle` records only an act that was sent
(`done.sent`, an `act`, no `bring`):
1. `outcome.classify` (bound: the act's action id and agent are the step's, F092 note);
2. an `unverifiable` outcome from the client (or no answer, an inconsistent or unknown answer, an unbound one)
   in Live, not stopped, gets one `step_done` check (verify = unverifiable):
   - before: the step check's row for the judged target (`session.step_before`), else the turn table's row;
   - after: one fresh **step** observe (skipped for a lost client or an exempt action), bounded by
     AFTER_OBSERVE_LIMIT_S; the target by its judged fingerprint exactly once, never by ref;
   - both Readbacks carry only the `selected` flag: no value, no window title, no wire readback (D5);
   - `model_exempt` actions (secure target, Private mode, put, keys) never reach the decisions model: the
     heuristic alone, else the default `unsure` (Rev 2 § 11.8);
   - a model `done` is `judged_done`, never `checked`; `unsure` and every default are `unverified`;
3. the record (OutcomeLog) and one JSON line with ids and closed enums only.
Worst case added per unverifiable step: AFTER_OBSERVE_LIMIT_S + the check's 0.4 s + 0.05 s = WORST_CASE_S;
verified, failed, refused and posted-key steps add nothing. Nothing here sends an act, retries or re-plans: a
check result is only stored.
"""

import asyncio
import json
import logging
from typing import Any

from hc.act.dispatcher import Dispatched
from hc.core.action import Action, Verb
from hc.decide.answers import StepAnswer
from hc.decide.check import ABANDON_S, DEFAULT_TIMEOUT_S
from hc.decide.from_action import Readback, TargetText, Verify, step_question
from hc.decide.heuristics import step_guess
from hc.safety.gate import Mode
from hc.safety.intent import classify as classify_intent
from hc.session.outcome import Cause, Kind, StepOutcome, classify
from hc.session.outcome_log import Judged, StepRecord, summary_lines
from hc.wire.observe import ObservationBody

log = logging.getLogger("hc.session.verify_step")
AFTER_OBSERVE_LIMIT_S = 2.25  # ADR 0038's step-observe timeout: 250 ms budget + 2 s reply grace
WORST_CASE_S = AFTER_OBSERVE_LIMIT_S + DEFAULT_TIMEOUT_S + ABANDON_S
CHECKED_CAUSES = frozenset({None, Cause.NO_ANSWER, Cause.INCONSISTENT, Cause.UNKNOWN_REASON, Cause.UNBOUND})
TYPED_VERBS = frozenset({Verb.PUT, Verb.KEYS})
FIRST = {Kind.VERIFIED: Judged.CHECKED, Kind.FAILED: Judged.NOT_DONE, Kind.REFUSED: Judged.REFUSED,
         Kind.UNVERIFIABLE: Judged.UNVERIFIED}  # fmt: skip
ANSWERED = {StepAnswer.DONE: Judged.JUDGED_DONE, StepAnswer.NOT_DONE: Judged.NOT_DONE}


def is_step(done: object) -> bool:
    """Only a sent act is a step (Rev 2 § 11.10): never a gate denial, an unsent act or a bring-forward."""
    return isinstance(done, Dispatched) and done.sent is True and done.act is not None and done.bring is None


async def settle(session: Any, io: Any, action: object, done: object) -> None:
    if not isinstance(action, Action) or not is_step(done):
        return
    assert isinstance(done, Dispatched) and done.act is not None
    bound = done.act.body.action_id == str(action.id) and done.act.agent == str(action.agent.id)
    outcome = classify(action.verb, done.status, done.reason, done.act_us, bound=bound)
    before = _before(session, action)
    session.step_before = None
    judged, source = FIRST[outcome.kind], None
    try:
        if (outcome.kind is Kind.UNVERIFIABLE and outcome.cause in CHECKED_CAUSES and not session.stopped
                and session.ctx.mode is Mode.LIVE):  # fmt: skip
            judged, source = await _check(session, io, action, before)
    finally:  # a cancel during the check still leaves the record (judged unverified)
        _record(session, io, action, outcome, judged, source)


def run_summary(session: Any, io: Any, tag: str) -> None:
    """Once per run, on every return path; only with at least one record. Never raises. First, an act that
    was written but whose result never came back (a tracked stop cancelled the wait) is settled as stopped."""
    try:
        written = session.acts.take_written() if session.acts is not None else None
        if written is not None:
            _record_stopped(session, io, *written)
    except Exception as err:
        log.warning("unsettled act not recorded: %s", type(err).__name__)
    try:
        lines = summary_lines(session.outcomes, str(session.agent.id), tag)
        if lines is None or not session.outcomes.take_summary_turn():
            return
        io.out(lines[0])
        io.out(lines[1])
    except Exception as err:
        log.warning("summary not printed: %s", type(err).__name__)


def _record_stopped(session: Any, io: Any, action: object, done: Dispatched) -> None:
    """Synchronous (a cancelled run's `finally`): no observe, no check; unverifiable / stopped / maybe."""
    if not isinstance(action, Action) or not is_step(done) or done.act is None:
        return
    bound = done.act.body.action_id == str(action.id) and done.act.agent == str(action.agent.id)
    outcome = classify(action.verb, done.status, done.reason, None, bound=bound)
    _record(session, io, action, outcome, FIRST[outcome.kind], None)


def model_exempt(action: Action, target: TargetText, session: Any) -> bool:
    """Rev 2 § 11.8: these steps never reach the decisions model."""
    if target.secure or session.private_app is not None or action.verb in TYPED_VERBS:
        return True
    return (
        action.target is not None and session.resolver.resolve(action.target) is None
    )  # unknown: fail closed


async def _check(session: Any, io: Any, action: Action, before: Readback) -> tuple[Judged, str | None]:
    target = _target_text(session, action)
    exempt = model_exempt(action, target, session)
    after = Readback()
    if not exempt and not io.lost.is_set():
        after = await _after(session, action)
    if session.stopped:
        return Judged.UNVERIFIED, None
    intent = classify_intent(action, session.resolver).intent
    question = step_question(action, intent=intent, target=target, verify=Verify.UNVERIFIABLE, before=before,
                             after=after)  # fmt: skip
    if exempt:
        sure = step_guess(question)
        answer, source = (sure, "heuristic") if sure is not None else (StepAnswer.UNSURE, "default")
    else:
        result = await session.checks.step_done(question)
        if result.bound_to != str(action.id):
            return Judged.UNVERIFIED, "default"
        answer, source = result.answer, result.source
    return ANSWERED.get(answer, Judged.UNVERIFIED), source


def _before(session: Any, action: Action) -> Readback:
    slot = session.step_before
    if slot is not None and slot[0] == str(action.id):
        return Readback(selected=slot[1])
    if action.target is None:
        return Readback()
    return Readback(selected=session.resolver.selected(action.target))


async def _after(session: Any, action: Action) -> Readback:
    observe = session.steps.observe
    if observe is None or action.target is None:
        return Readback()
    try:
        fingerprint = session.resolver.fingerprint(action.target)
        body = await asyncio.wait_for(observe(action.id), AFTER_OBSERVE_LIMIT_S)
    except TimeoutError, KeyError:
        return Readback()
    if type(body) is not ObservationBody or body.reach != "ok":
        return Readback()
    if body.app.bundle_id != session.target.bundle_id or body.app.pid != session.turn_pid:
        return Readback()
    matched = [e for e in body.elements if e.fingerprint == fingerprint]
    return Readback(selected="selected" in matched[0].flags) if len(matched) == 1 else Readback()


def _target_text(session: Any, action: Action) -> TargetText:
    info = session.resolver.resolve(action.target) if action.target is not None else None
    if info is None:
        return TargetText()
    label = info.label or ""
    return TargetText(label=label, near="" if label else (info.near or ""), secure=info.secure is True)


def _record(session: Any, io: Any, action: Action, outcome: StepOutcome, judged: Judged,
            source: str | None) -> None:  # fmt: skip
    rec = StepRecord(action_id=str(action.id), agent=str(action.agent.id), app=action.app.bundle_id,
                     verb=action.verb, outcome=outcome, judged=judged, judged_source=source)  # fmt: skip
    if not session.outcomes.record(rec):
        return
    cause = None if outcome.cause is None else outcome.cause.value
    io.out(json.dumps({"event": "outcome", "action_id": rec.action_id, "agent": rec.agent, "app": rec.app,
                       "verb": rec.verb.value, "kind": outcome.kind.value, "cause": cause,
                       "effect": outcome.effect.value, "judged": judged.value, "judged_source": source},
                      sort_keys=True, ensure_ascii=True, separators=(",", ":")))  # fmt: skip
