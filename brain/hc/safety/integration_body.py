"""integrations (ADR 0085): the wire `integration` args an `integration` Action stands for, exactly as the
gate judged it, and the wire app of such a step. Like the files tool's stat -> op binding (ADR 0079): a move
or delete carries the read-only stat's facts (`attendees`, the event's times before the change) in its args,
so the decision's digest binds them; they go to the client as `judged`, which it re-reads right before the
change (`stale` when they differ). A body is minted only when the args have exactly this shape.
"""

import re
from typing import Any

from hc.core.action import Action, Verb

# Always all present (empty text / 0 when they don't apply)
ACTION_KEYS = frozenset({"cu", "capability", "op", "purpose", "span", "start", "end", "id", "title",
                         "collection", "location", "notes", "due", "name", "attendees", "was_start",
                         "was_end", "summary"})  # fmt: skip
OPS = {"calendar": frozenset({"stat", "list", "create", "move", "delete"}),
       "reminders": frozenset({"list", "create", "complete"}),
       "contacts": frozenset({"resolve"})}  # fmt: skip
JUDGED_OPS = frozenset({"move", "delete"})  # the changes the stat's facts are bound into
SPANS = frozenset({"today", "tomorrow", "this_week", "overdue", "all", "range"})
_MINUTE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}")
_TEXT = ("title", "collection", "location", "notes", "name", "id")
WIRE_APP = "integration.{}"  # the step's wire app: the capability (no app; the client's store does the work)


def _minute(value: object) -> bool:
    return value == "" or (type(value) is str and _MINUTE.fullmatch(value) is not None)


def integration_args(action: Action) -> dict[str, Any] | None:
    """The wire args, or None when the Action's args aren't exactly an integration step's."""
    a = action.args
    if action.verb is not Verb.INTEGRATION or set(a) != ACTION_KEYS or a["cu"] != "integration":
        return None
    cap, op, purpose, span = a["capability"], a["op"], a["purpose"], a["span"]
    if type(cap) is not str or cap not in OPS or type(op) is not str or op not in OPS[cap]:
        return None
    if not all(type(a[k]) is str for k in (*_TEXT, "purpose", "span", "summary")):
        return None
    if not all(_minute(a[k]) for k in ("start", "end", "due", "was_start", "was_end")):
        return None
    if span and span not in SPANS:
        return None
    if (op == "stat") != bool(purpose) or (purpose and purpose not in JUDGED_OPS):
        return None
    if a["attendees"] not in (0, 1) or type(a["attendees"]) is not int:
        return None
    judged = None
    if op in JUDGED_OPS:
        if not a["was_start"] or not a["was_end"]:
            return None  # a change without its stat's facts is never minted
        judged = {"has_attendees": a["attendees"] == 1, "start": a["was_start"], "end": a["was_end"]}
    elif a["attendees"] or a["was_start"] or a["was_end"]:
        return None
    return {"capability": cap, "op": op, "purpose": purpose or None, "span": span or None,
            "start": a["start"] or None, "end": a["end"] or None, "id": a["id"] or None,
            "title": a["title"] or None, "collection": a["collection"] or None,
            "location": a["location"] or None, "notes": a["notes"] or None, "due": a["due"] or None,
            "name": a["name"] or None, "judged": judged}  # fmt: skip


def wire_app(action: Action) -> dict[str, Any]:
    return {"bundle_id": WIRE_APP.format(action.args.get("capability")), "pid": None}


__all__ = ["ACTION_KEYS", "integration_args", "wire_app"]
