"""Settling the undo journal from an act's outcome (F062, ADR 0048; docs/sprints/F062.md Rev 3 S1).

The journal status follows F061's `classify(...).effect` (ADR 0047), so the two can't drift (T47):
none -> not_applied, maybe -> uncertain, changed -> applied (the journal then checks the range itself).
An act that never reached the client is not_applied; one that may have (a raising send, a cancel, an error
after the write) is uncertain. Lives in `hc.session` so `hc.act` never imports the session's outcome model.
"""

from typing import Any

from hc.act.journal import APPLIED, NOT_APPLIED, UNCERTAIN, UndoJournal
from hc.core.action import Verb
from hc.session.outcome import Effect, classify


def journal_status(effect: Effect) -> str:
    if effect is Effect.NONE:
        return NOT_APPLIED
    if effect is Effect.CHANGED:
        return APPLIED
    return UNCERTAIN


def settle_result(journal: UndoJournal, agent: str, action_id: str, status: str, reason: str | None,
                  act_us: int | None, range_: Any) -> str | None:  # fmt: skip
    """The status the entry settled to, or None when the act has no pending entry (not a text act)."""
    if not journal.pending(agent, action_id):
        if range_ is not None:
            journal.range_unexpected += 1
        return None
    effect = classify(Verb.PUT, status, reason, act_us, bound=True).effect
    entry = journal.settle(agent, action_id, journal_status(effect), range_)
    return None if entry is None else entry.status


def settle_abandoned(journal: UndoJournal, agent: str, action_id: str, *, written: bool) -> None:
    """Rev 2 R2: an entry still pending when `deliver` ends (cancel, exception, not sent)."""
    if journal.pending(agent, action_id):
        journal.settle(agent, action_id, UNCERTAIN if written else NOT_APPLIED)
