"""The gate's decision records (F037 rev 2 item 4): what each Live, non-deny decision was about.

Gate.decide records `decision_id -> Record` for every Live decision that may lead to input (allow or a
confirm), with a digest of the exact Action and the wire bodies derived from it at decide time. Ticket
minting (hc.safety.tickets) looks the decision up here, so a GateDecision built anywhere else, or edited
with dataclasses.replace, can't be ticketed. Each body kind is consumed once.

Only hc.safety may import this module (tests/guardrails/ticket_keys.py). The store is bounded: the oldest
records are dropped first, and a dropped record simply can't be ticketed (fail closed).

Session epoch (security review): each record and approval carries the key epoch it was made in. A new
ticket key or a dropped one (`advance()`) moves the epoch and clears both stores, so nothing decided or
approved in one client session can be ticketed in the next. Approvals are one-shot: the ConfirmQueue
records one (`record_approval`, via tickets.approve) and `tickets.confirmed` consumes it (`take_approval`).
"""

import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

MAX_RECORDS = 1024


@dataclass(frozen=True, slots=True)
class Record:
    digest: bytes
    action_id: str
    agent_id: str
    bundle_id: str
    pid: int | None
    mode: str
    outcome: str
    epoch: int
    act_body: dict[str, Any] | None  # None: no wire act for this verb, or the target didn't resolve
    app_target: dict[str, Any] = field(default_factory=dict)  # for bring_forward
    focus: bool = False  # F053: a focus-change decision (bring_forward verb, verified pid): bf tickets only
    input_body: dict[str, Any] | None = None  # vision-core: a computer-use decision mints `input` tickets only
    used: set[str] = field(default_factory=set)


_lock = threading.Lock()
_records: OrderedDict[str, Record] = OrderedDict()
_approvals: OrderedDict[str, tuple[str, int]] = OrderedDict()
_epoch = [0]  # a one-element list, so it changes without a `global` statement


def epoch() -> int:
    with _lock:
        return _epoch[0]


def advance() -> None:
    """A new key epoch: forget every decision record and approval."""
    with _lock:
        _epoch[0] += 1
        _records.clear()
        _approvals.clear()


def record_approval(decision_id: str, action_id: str) -> None:
    with _lock:
        _approvals[decision_id] = (action_id, _epoch[0])
        while len(_approvals) > MAX_RECORDS:
            _approvals.popitem(last=False)


def take_approval(decision_id: str) -> tuple[str, int] | None:
    """(action_id, epoch) of the recorded approval, once; None if there is none."""
    with _lock:
        return _approvals.pop(decision_id, None)


def record(decision_id: str, entry: Record) -> None:
    with _lock:
        _records[decision_id] = entry
        while len(_records) > MAX_RECORDS:
            _records.popitem(last=False)


def peek(decision_id: str) -> Record | None:
    with _lock:
        return _records.get(decision_id)


def take(decision_id: str, kind: str) -> Record | None:
    """The record, once per kind ("act" or "bring_forward"); None if unknown or already used."""
    with _lock:
        entry = _records.get(decision_id)
        if entry is None or kind in entry.used:
            return None
        entry.used.add(kind)
        if {"act", "bring_forward"} <= entry.used:
            del _records[decision_id]
        return entry
