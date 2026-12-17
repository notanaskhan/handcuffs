"""Confirmed-decision registry and approval checks for hc.safety.tickets (F037 security re-check).

Every ConfirmedDecision that `tickets.confirmed()` makes is registered here, keyed by the object's id
and holding the object itself, so the id can't be recycled. The entry keeps its own copy of what the
ticket depends on: the decision, the claim registry, the key epoch and the queue's stop check.
`tickets.issue` accepts only an object found here and reads those values from the entry, never from the
object, so `object.__setattr__` on a real ConfirmedDecision changes nothing, and an object built with
`__new__` is simply not here. Entries are one-shot (taken before minting) and forgotten with the key.

Only hc/safety/tickets.py may import this module (tests/guardrails/ticket_keys.py). The approval store
itself is in hc.safety.ledger; this module checks the shape of an approval.
"""

import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, fields, is_dataclass
from typing import Final

from hc.core.claims import ClaimRegistry
from hc.safety.gate import GateDecision
from hc.safety.tiers import Proceed, Tier

MAX_ENTRIES: Final = 1024
APPROVED_FIELDS: Final = ("action_id", "decision_id")
HEADS_UP_FIELDS: Final = ("action_id", "decision_id", "by")
APPROVAL_MODULE: Final = "hc.session.confirm_types"  # where the ConfirmQueue's result types live


@dataclass(frozen=True, slots=True)
class Entry:
    made: object
    decision: GateDecision
    claims: ClaimRegistry
    epoch: int
    still_valid: Callable[[], bool]


_lock = threading.Lock()
_entries: OrderedDict[int, Entry] = OrderedDict()


def register(made: object, decision: GateDecision, claims: ClaimRegistry, epoch: int,
             still_valid: Callable[[], bool]) -> None:  # fmt: skip
    with _lock:
        _entries[id(made)] = Entry(made, decision, claims, epoch, still_valid)
        while len(_entries) > MAX_ENTRIES:
            _entries.popitem(last=False)


def lookup(made: object) -> Entry | None:
    with _lock:
        entry = _entries.get(id(made))
        return entry if entry is not None and entry.made is made else None


def take(made: object) -> Entry | None:
    with _lock:
        entry = _entries.get(id(made))
        if entry is None or entry.made is not made:
            return None
        del _entries[id(made)]
        return entry


def forget() -> None:
    with _lock:
        _entries.clear()


def approval_of(approved: object) -> tuple[str, str, Tier] | None:
    """(action_id, decision_id, tier) if `approved` is exactly one of the ConfirmQueue's approvals, else None.

    An `Approved` (the user typed y) gives Tier.MUST: valid for both tiers. A `HeadsUpApproved` (Now or the
    countdown ran out) gives Tier.HEADS_UP, which tickets accepts only for a heads-up decision (F044).
    Exact module, type name and field tuple; `by` must be exactly a Proceed; ids must be str (ActionId is).
    """
    kind = type(approved)
    if kind.__module__ != APPROVAL_MODULE or not is_dataclass(approved):
        return None
    names = tuple(f.name for f in fields(approved))
    if kind.__name__ == "Approved" and names == APPROVED_FIELDS:
        tier = Tier.MUST
    elif kind.__name__ == "HeadsUpApproved" and names == HEADS_UP_FIELDS:
        if type(getattr(approved, "by", None)) is not Proceed:
            return None
        tier = Tier.HEADS_UP
    else:
        return None
    action_id, decision_id = getattr(approved, "action_id", None), getattr(approved, "decision_id", None)
    if not isinstance(action_id, str) or not isinstance(decision_id, str):
        return None
    return action_id, decision_id, tier


def still(check: object) -> bool:
    try:
        return callable(check) and check() is True
    except Exception:
        return False


def claim_held(claims: object, d: GateDecision) -> bool:
    if type(claims) is not ClaimRegistry:
        return False
    try:
        holder = claims.holder(d.app.bundle_id)
    except Exception:
        return False
    return holder is not None and holder.id == d.agent.id
