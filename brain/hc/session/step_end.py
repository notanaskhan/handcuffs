"""After one submitted action of a planner turn (hc.session.run_once._turn): go on, end the run, or re-plan.

Split out of run_once.py (F185 merge with F066: the turn loop stays under the 400-line limit). Each function
returns None (the turn goes on), the run's `Outcome`, `Stale` (F050) or `Retry` (F067): both re-plan.
- `ended`: the one closed table `verdict_for` (docs/sprints/F067.md § 1): a client `stale` re-plans (F050), a
  client `unreachable` is exit 4 (F051), failed / unverifiable / expired / busy re-plan (F067), anything else
  not verified ends the run (exit 11); otherwise the step check's refusal (`refused_step`) decides;
- `refused_step`: the step check's or F179's re-check refusal: re-plan, unreachable, a lost client, or exit
  11;
- `after_card` (F183): the armed Live card, then the confirmed path; only a confirmed act that went out
  lets the turn go on; a decline prints its fixed line and record (ids and the closed reason only); a
  declined one-tap card or a timed-out card is a final `Retry` (the run pauses; F067 security review)."""

import json
from enum import StrEnum
from typing import Any

from hc.act.dispatcher import Dispatched
from hc.core.action import Action, Verb
from hc.safety.focus_moved import FOCUS_MOVED, RECHECK_FAILED, STALE_TARGET, UNREACHABLE
from hc.safety.gate import GateDecision
from hc.session import observe_text, verify_step
from hc.session import run_text as text
from hc.session.confirm import CancelReason
from hc.session.live_confirm import Declined, Halted, LiveConfirm
from hc.session.observe_once import Outcome
from hc.session.outcome import Cause, Kind, classify
from hc.session.replan import Retry, Stale, Why
from hc.session.session import Session
from hc.session.stale_lines import PLAN_STALE
from hc.session.stop import stopped_outcome


class Next(StrEnum):
    """F067 § 1: what one step's result means for the turn."""

    GO = "go"
    STALE = "stale"
    UNREACHABLE = "unreachable"
    RETRY = "retry"
    TERMINAL = "terminal"


RETRY_REFUSALS = frozenset({"expired", "busy"})  # nothing was posted; the client may take it next time
RETRY_DECLINES = frozenset({CancelReason.DECLINED, CancelReason.TIMEOUT, CancelReason.OTHER_INPUT})
_GOES_ON = (Kind.VERIFIED, Cause.NO_READBACK)
# One-tap consequential classes (ADR 0055): always_confirm.send/spend/delete (incl. keys:unplaced)/quit/grant
# and every name-floor id. Matched by family prefix, so a later rule in either family is one-tap too.
ONE_TAP_FAMILIES = ("always_confirm.", "name_floor.")


def verdict_for(verb: Verb, status: object, reason: object, act_us: object, *, bound: bool) -> Next:
    """The § 1 table (Rev 2 R3): keyed on the wire status and reason; a wire `verified` goes on only when
    `classify` agrees (verified, or a posted key with no read-back). Anything unmatched is terminal."""
    if status is None:
        return Next.GO  # nothing was sent: a gate outcome, never a step (ADR 0047 § 4)
    outcome = classify(verb, status, reason, act_us, bound=bound)
    if status == "verified":
        return Next.GO if outcome.kind in _GOES_ON or outcome.cause in _GOES_ON else Next.TERMINAL
    if status == "refused" and reason == "stale":  # F050/F051 rows, keyed on the wire as before
        return Next.STALE
    if status == "refused" and reason == "unreachable":
        return Next.UNREACHABLE
    if outcome.cause is Cause.UNKNOWN_REASON or outcome.cause is Cause.UNBOUND:
        return Next.TERMINAL
    if status == "refused":
        return Next.RETRY if reason in RETRY_REFUSALS else Next.TERMINAL
    return Next.RETRY if status in ("failed", "unverifiable") else Next.TERMINAL


def ended(session: Session, io: Any, tag: str, done: Dispatched, step: int,
          action: Action) -> Outcome | Stale | Retry | None:  # fmt: skip
    """After one submitted action: None (the turn goes on), the run's outcome, Stale or Retry (re-plan)."""
    act = done.act
    bound = act is not None and act.body.action_id == str(action.id) and act.agent == str(action.agent.id)
    got = verdict_for(action.verb, done.status, done.reason, done.act_us, bound=bound)
    if got is not Next.GO and session.stopped:
        return stopped_outcome(session.stop_switch.source)
    if got is Next.STALE:
        return Stale(step)  # F050: the client's re-verify found the target changed
    if got is Next.UNREACHABLE:  # F051: the client's own pre-act check
        return Outcome(observe_text.EXIT_UNREACHABLE, stderr=text.client_unreachable(session.target.name))
    if got is Next.RETRY:
        outcome = classify(action.verb, done.status, done.reason, done.act_us, bound=bound)
        return Retry(step, Why.FAILED, outcome)
    if got is Next.TERMINAL:  # F049: the result line is printed; the rest of the turn is dropped
        return Outcome(text.EXIT_TURN)
    return None if session.replan is None else refused_step(session, io, tag, step)


def refused_step(session: Session, io: Any, tag: str, step: int) -> Outcome | Stale | Retry:
    """The step check (or F179's re-check) refused: re-plan, unreachable, a lost client, or exit 11."""
    rule = session.replan
    if rule == STALE_TARGET:
        return Stale(step)
    if rule == PLAN_STALE:  # F067: the screen changed since the plan (stale_lines)
        return Retry(step, Why.CHANGED)
    if rule == UNREACHABLE and session.unreachable is not None:
        return Outcome(observe_text.EXIT_UNREACHABLE,
                       stderr=observe_text.reach_line(session.unreachable, session.target.name))  # fmt: skip
    if rule == RECHECK_FAILED and io.lost.is_set():  # the client went away mid-step (§ 11.5): exit 6
        return Outcome(observe_text.EXIT_NO_OBSERVATION, stderr=observe_text.DISCONNECTED, lost=True)
    if rule == FOCUS_MOVED:
        io.err(f"{tag} {text.FOCUS_MOVED}")
    else:  # the barrier stays set after a failed re-check: it tells a wait's re-check from a plain step's
        io.err(f"{tag} {text.RECHECK_FAILED if session.barrier.waited else text.STEP_RECHECK_FAILED}")
    return Outcome(text.EXIT_TURN)


async def after_card(session: Session, io: Any, confirm: LiveConfirm, tag: str, action: Any,
                     done: Dispatched, step: int) -> Dispatched | Outcome | Stale | Retry:  # fmt: skip
    """F183: the card, then the confirmed path; only a confirmed act that went out lets the turn go on."""
    got = await confirm.resolve(action, done)
    await verify_step.settle(session, io, action, got)  # F061 Rev 2 § 11.3: a sent act, before any return
    if isinstance(got, Halted) or session.stopped:
        return stopped_outcome(session.stop_switch.source)
    if isinstance(got, Declined):
        retry = got.reason in RETRY_DECLINES  # F067: the rest of the turn is dropped
        final = retry and (got.reason is CancelReason.TIMEOUT or one_tap(done.decision))
        io.out(text.declined(tag, got.reason.value, replan=retry and not final))
        io.out(_declined_record(action, done, got))
        return Retry(step, Why.DECLINED, final=final) if retry else Outcome(text.EXIT_TURN)
    if got.event == "ready":  # sent (F049's sender makes an unsent act `denied`); its status decides next
        return got
    if session.replan is not None:  # F179 (c): the re-check after the card refused
        return refused_step(session, io, tag, step)
    return Outcome(text.EXIT_TURN)


def one_tap(decision: object) -> bool:
    """F067 security review MEDIUM: a declined card of a one-tap consequential class pauses the run instead of
    re-planning. Fails closed: only a gate decision whose rule ids are all known and none one-tap re-plans."""
    rules = decision.rule_ids if type(decision) is GateDecision else None
    if type(rules) is not tuple or not rules or not all(type(r) is str for r in rules):
        return True
    return any(r.startswith(ONE_TAP_FAMILIES) for r in rules)


def _declined_record(action: Any, done: Dispatched, got: Declined) -> str:
    decision = done.decision
    record = {"event": "declined", "action_id": str(action.id), "agent": str(action.agent.id),
              "decision_id": None if decision is None else decision.decision_id,
              "reason": got.reason.value}  # fmt: skip
    return json.dumps(record, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
