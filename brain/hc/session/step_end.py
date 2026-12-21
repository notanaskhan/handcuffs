"""After one submitted action of a planner turn (hc.session.run_once._turn): go on, end the run, or re-plan.

Split out of run_once.py (F185 merge with F066: the turn loop stays under the 400-line limit; no behaviour
change). Each function returns None (the turn goes on), the run's `Outcome`, or `Stale` (F050: re-plan):
- `ended`: a result other than verified ends the turn (F049), a client `stale` re-plans (F050), a client
  `unreachable` is exit 4 (F051); otherwise the step check's refusal (`refused_step`) decides;
- `refused_step`: the step check's or F179's re-check refusal: re-plan, unreachable, a lost client, or exit
  11;
- `after_card` (F183): the armed Live card, then the confirmed path; only a confirmed act that went out
  lets the turn go on; a decline prints its fixed line and record (ids and the closed reason only)."""

import json
from typing import Any

from hc.act.dispatcher import Dispatched
from hc.safety.focus_moved import FOCUS_MOVED, RECHECK_FAILED, STALE_TARGET, UNREACHABLE
from hc.session import observe_text, verify_step
from hc.session import run_text as text
from hc.session.live_confirm import Declined, Halted, LiveConfirm
from hc.session.observe_once import Outcome
from hc.session.replan import Stale
from hc.session.session import Session
from hc.session.stop import stopped_outcome


def ended(session: Session, io: Any, tag: str, done: Dispatched, step: int) -> Outcome | Stale | None:
    """After one submitted action: None (the turn goes on), the run's outcome, or Stale (re-plan)."""
    if done.status not in (None, "verified"):  # F049: the result line is printed; the rest is stale
        if session.stopped:
            return stopped_outcome(session.stop_switch.source)
        if done.status == "refused" and done.reason == "stale":
            return Stale(step)  # F050: the client's re-verify found the target changed
        if done.status == "refused" and done.reason == "unreachable":  # F051: the client's own pre-act check
            return Outcome(observe_text.EXIT_UNREACHABLE, stderr=text.client_unreachable(session.target.name))
        return Outcome(text.EXIT_TURN)
    return None if session.replan is None else refused_step(session, io, tag, step)


def refused_step(session: Session, io: Any, tag: str, step: int) -> Outcome | Stale:
    """The step check (or F179's re-check) refused: re-plan, unreachable, a lost client, or exit 11."""
    rule = session.replan
    if rule == STALE_TARGET:
        return Stale(step)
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
                     done: Dispatched, step: int) -> Dispatched | Outcome | Stale:  # fmt: skip
    """F183: the card, then the confirmed path; only a confirmed act that went out lets the turn go on."""
    got = await confirm.resolve(action, done)
    await verify_step.settle(session, io, action, got)  # F061 Rev 2 § 11.3: a sent act, before any return
    if isinstance(got, Halted) or session.stopped:
        return stopped_outcome(session.stop_switch.source)
    if isinstance(got, Declined):
        io.out(text.declined(tag, got.reason.value))
        io.out(_declined_record(action, done, got))
        return Outcome(text.EXIT_TURN)
    if got.event == "ready":  # sent (F049's sender makes an unsent act `denied`); its status decides next
        return got
    if session.replan is not None:  # F179 (c): the re-check after the card refused
        return refused_step(session, io, tag, step)
    return Outcome(text.EXIT_TURN)


def _declined_record(action: Any, done: Dispatched, got: Declined) -> str:
    decision = done.decision
    record = {"event": "declined", "action_id": str(action.id), "agent": str(action.agent.id),
              "decision_id": None if decision is None else decision.decision_id,
              "reason": got.reason.value}  # fmt: skip
    return json.dumps(record, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
