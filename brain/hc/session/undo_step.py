"""One undo of the agent's newest text change (F063, docs/sprints/F063.md § 0.1, Rev 2; ADR 0059).

`undo_last` is the undo command's one entry (action-path guardrail: path `undo`). In order:
1. a stopped session does nothing; the journal's pick (`hc.act.undo.pick`) refuses with its fixed cause;
2. the target is claimed (released, the turn ended and the cursor hidden on every way out);
3. one fresh observation through the session's Sender; the plan re-verifies and re-reads on it (no Action
   when the text changed); every row ref is shown, so the field's ref is always known (V15);
4. right before the submit, `recheck` (no await in between, V4); then `Session.submit`: the armed-Live step
   re-observe, the Gate with every stage, the dispatcher's ticket, `ActSender.deliver` (which journals the
   undo's own `replace_range` and settles it on every path);
5. the target entry settles from that own entry (`hc.act.undo.settle`), also on a cancel or an error, which
   then propagates (a written act's stopped `result:` line is printed once via `take_written`);
6. one fixed line (`undo_text`). Undo never shows a card: a held (confirm) decision is `asks` (V1).
No model is asked anything here beyond what the gate itself asks for a `put`; no text is printed.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from hc.act import undo
from hc.act.undo import APPLIED, NOT_APPLIED, PENDING, UNCERTAIN
from hc.core.ids import ActionId, TurnId
from hc.observe.table import ElementTable
from hc.session import undo_text as ut
from hc.session.observe_once import REPLY_GRACE_S, Outcome, Target, fetch_observation
from hc.session.overlay_send import hide_cursor
from hc.session.run_once import TurnIO
from hc.session.session import Session


@dataclass(frozen=True, slots=True)
class UndoResult:
    cause: str  # a hc.act.undo cause or an undo_text cause
    sent: bool  # an act was written to the client


async def undo_last(session: Session, io: TurnIO, *, grace_s: float = REPLY_GRACE_S) -> UndoResult:
    agent, app = session.agent, session.target.name

    def say(cause: str, n: int = 0) -> None:
        io.out(ut.line(cause, agent.name, app, n))

    if session.stopped:
        return UndoResult(ut.STOPPED, sent=False)
    acts = session.acts
    picked = undo.pick(acts.journal, str(agent.id)) if acts is not None else undo.Refusal(undo.NOTHING)
    if isinstance(picked, undo.Refusal):
        say(picked.cause)
        return UndoResult(picked.cause, sent=False)
    if session.claim_target() is not None:
        say(ut.NOT_DONE)
        return UndoResult(ut.NOT_DONE, sent=False)
    try:
        return await _undo(session, io, picked, say, grace_s)
    finally:
        try:
            await hide_cursor(acts, str(agent.id))
        finally:
            session.end_turn()
            session.release_target()


async def _undo(session: Session, io: TurnIO, entry: undo.Entry, say: Callable[..., None],
                grace_s: float) -> UndoResult:  # fmt: skip
    acts = session.acts
    assert acts is not None
    journal = acts.journal
    target = Target(name=session.target.name, bundle_id=session.target.bundle_id)
    got = await fetch_observation(session.sender(io.send), target, io.inbox, io.lost, labels=session.labels,
                                  clock=io.clock, timing=io.timing, grace_s=grace_s, agent=session.agent,
                                  floor=io.floor)  # fmt: skip
    if session.stopped:
        return UndoResult(ut.STOPPED, sent=False)
    if isinstance(got, Outcome):
        say(ut.NOT_DONE)
        return UndoResult(ut.NOT_DONE, sent=False)
    body = got[0].body
    action = undo.plan(entry, body, agent=session.agent, app_name=target.name, turn=TurnId.new())
    if isinstance(action, undo.Refusal):
        say(action.cause)
        return UndoResult(action.cause, sent=False)
    table = replace(ElementTable.from_observation(body), app_name=target.name)
    session.begin_turn(table, frozenset(row.ref for row in table.rows), pid=body.app.pid,
                       language=body.app_language)  # fmt: skip

    async def reobserve(step_action: ActionId | None = None) -> Any:
        """The armed-Live step re-observe (F050/F051) for the undo's act: same Sender, labels and floor."""
        fresh = await fetch_observation(session.sender(io.send), target, io.inbox, io.lost,
                                        labels=session.labels, clock=io.clock, timing=io.timing,
                                        grace_s=grace_s, agent=session.agent, floor=io.floor, step=True,
                                        action=step_action)  # fmt: skip
        return None if isinstance(fresh, Outcome) else fresh[0].body

    session.steps.observe = reobserve
    again = undo.recheck(journal, entry)
    if again is not None:
        say(again.cause)
        return UndoResult(again.cause, sent=False)
    agent_id = str(session.agent.id)
    try:
        done = await session.submit(action)
    except BaseException:
        own = undo.own_status(journal, agent_id, str(action.id))
        undo.settle(journal, entry, own)
        if own in (UNCERTAIN, PENDING):
            acts.take_written()  # the stopped `result:` line, once
        raise
    own = undo.own_status(journal, agent_id, str(action.id))
    undo.settle(journal, entry, own)
    cause = _cause(own, done)
    say(cause, undo.shown_count(entry.new_text) if cause == ut.UNDONE else 0)
    return UndoResult(cause, sent=own in (APPLIED, UNCERTAIN, PENDING) or (own == NOT_APPLIED and done.sent))


def _cause(own: str | None, done: Any) -> str:
    if own == APPLIED:
        return ut.UNDONE
    if own in (UNCERTAIN, PENDING):
        return ut.MAYBE
    if own == NOT_APPLIED and done.sent and done.status == "refused" and done.reason == "stale":
        return undo.CHANGED  # the client's expect check (Rev 2 V7: nothing was written)
    if own is None and done.event == "held":
        return ut.ASKS
    return ut.NOT_DONE
