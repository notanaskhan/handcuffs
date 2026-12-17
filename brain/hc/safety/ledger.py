"""The gate's decision records (F037 rev 2 item 4): what each Live, non-deny decision was about.

Gate.decide records `decision_id -> Record` for every Live decision that may lead to input (allow or a
confirm), with a digest of the exact Action and the wire bodies derived from it at decide time. Ticket
minting (hc.safety.tickets) looks the decision up here, so a GateDecision built anywhere else, or edited
with dataclasses.replace, can't be ticketed. Each body kind is consumed once.

Only hc.safety may import this module (tests/guardrails/ticket_keys.py). The store is bounded: the oldest
records are dropped first, and a dropped record simply can't be ticketed (fail closed).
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
    act_body: dict[str, Any] | None  # None: no wire act for this verb, or the target didn't resolve
    app_target: dict[str, Any] = field(default_factory=dict)  # for bring_forward
    used: set[str] = field(default_factory=set)


_lock = threading.Lock()
_records: OrderedDict[str, Record] = OrderedDict()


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
