"""integrations (ADR 0085): one calendar / reminders / contacts operation as the gate's `integration` Action,
its `CuStep` and its view.

The Action's app is the front app (the context the user asked from: a password manager, System Settings or
handcuffs in front still denies, docs/policy.md); its args are always the full fixed set
(hc.safety.integration_body.ACTION_KEYS): the capability, the operation, every request field, and for an
event move or delete the read-only stat's facts (`attendees`, the event's times before the change), plus the
card's summary built here from those facts. The decision's digest binds them all; the wire body's
`integration` args are rebuilt from them and the client re-checks the judged facts right before the change.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from hc.core.action import Action, Verb
from hc.core.ids import ActionId, TurnId
from hc.core.printable import safe_text
from hc.core.refs import AgentRef, AppRef
from hc.cu.integrations import MINUTE, IntegrationReq
from hc.safety.cu_body import ARG_KEYS, CuStep
from hc.safety.integration_body import integration_args
from hc.wire.integration import IntegrationEvent, IntegrationReminder

TITLE_MAX = 60
NOTIFIES = " Others are invited and will be told."
ONE_OCCURRENCE = " This occurrence only (it repeats)."
READS = {"calendar": "Read your calendar", "reminders": "Read your reminders",
         "contacts": "Look up a contact"}  # fmt: skip


def when(value: str | None) -> str:
    """ "Thu 25 Dec 15:00" for a local minute; the text as given when it isn't one."""
    if not value:
        return ""
    try:
        return datetime.strptime(value, MINUTE).strftime("%a %d %b %H:%M")
    except ValueError:
        return value


def _span(start: str | None, end: str | None) -> str:
    if start and end and start[:10] == end[:10]:
        return f"{when(start)}-{end[11:]}"
    return f"{when(start)} to {when(end)}"


def _title(text: str | None) -> str:
    return f'"{safe_text(text or "untitled", TITLE_MAX)}"'


def summary(req: IntegrationReq, event: IntegrationEvent | None,
            todo: IntegrationReminder | None = None) -> str:  # fmt: skip
    """The card's one sentence (shown escaped, in the untrusted block: titles are the user's data). Security
    pass 2026-12-25: it never promises an undo (none is replayed yet), and says when a change touches one
    occurrence of a repeating event."""
    if req.op == "create" and req.capability == "calendar":
        where = f" to {safe_text(req.collection, TITLE_MAX)}" if req.collection else ""
        return f"Add {_title(req.title)} on {_span(req.start, req.end)}{where}?"
    if req.op == "create":
        due = f", due {when(req.due)}" if req.due else ""
        return f"Add the to-do {_title(req.title)}{due}?"
    if req.op == "complete":
        return f"Mark the to-do {_title(todo.title)} done?" if todo is not None else "Mark the to-do done?"
    if req.op in ("move", "delete", "stat"):
        title = _title(event.title) if event is not None else "the event"
        was = f" ({_span(event.start, event.end)})" if event is not None else ""
        tail = ONE_OCCURRENCE if event is not None and event.repeats else ""
        tail += NOTIFIES if event is not None and event.has_attendees else ""
        if req.op == "move":
            return f"Move {title}{was} to {_span(req.start, req.end)}?{tail}"
        if req.op == "delete":
            return f"Delete {title}{was}?{tail}"
        return f"Check {title}"
    return READS[req.capability]


def args_of(req: IntegrationReq, op: str, event: IntegrationEvent | None,
            todo: IntegrationReminder | None = None, deletes: int = 0) -> dict[str, str | int]:  # fmt: skip
    """`event` / `todo`: the stat's facts, bound into a move / delete / complete."""
    judged = op in ("move", "delete") and event is not None
    done = op == "complete" and todo is not None
    was_start, was_collection = "", ""
    if judged and event is not None:
        was_start, was_collection = event.start, event.calendar or ""
    elif done and todo is not None:
        was_start, was_collection = todo.due or "", todo.list or ""
    return {
        "cu": "integration", "capability": req.capability, "op": op,
        "purpose": req.op if op == "stat" else "", "span": req.span or "", "start": req.start or "",
        "end": req.end or "", "id": req.id or "", "title": req.title or "",
        "collection": req.collection or "", "location": req.location or "", "notes": req.notes or "",
        "due": req.due or "", "name": req.name or "",
        "attendees": int(event.has_attendees) if judged and event is not None else 0,
        "was_start": was_start, "was_end": event.end if judged and event is not None else "",
        "was_collection": was_collection, "deletes": deletes, "summary": summary(req, event, todo),
    }  # fmt: skip


@dataclass(frozen=True, slots=True)
class IntegrationView:
    """The gate's resolver for an integration step: no element (nothing on screen is touched), the member
    named `<capability>.<op>` for the policy table, never a dialog. Immutable."""

    cu_step: CuStep
    member: str

    def policy_facts(self) -> dict[str, object]:
        return {"member": self.member}

    def grant_view(self) -> bool:
        return False

    def resolve(self, ref: str) -> None:
        return None

    def focused(self) -> None:
        return None

    def table_gen(self) -> int:
        return 0

    def fingerprint(self, ref: str) -> None:
        return None

    def focused_fingerprint(self) -> None:
        return None


def build(req: IntegrationReq, op: str, event: IntegrationEvent | None, *, shot_id: str, agent: AgentRef,
          app: AppRef, turn: TurnId, line_no: int, todo: IntegrationReminder | None = None,
          deletes: int = 0) -> tuple[Action, IntegrationView]:  # fmt: skip
    """`op` is the request's operation, or `stat` (the read-only check before an event move or delete)."""
    action = Action(id=ActionId.new(), agent=agent, app=app, verb=Verb.INTEGRATION,
                    args=args_of(req, op, event, todo, deletes), turn=turn, line_no=line_no)  # fmt: skip
    wire: Any = integration_args(action)
    args: dict[str, Any] = dict.fromkeys(ARG_KEYS)
    args["integration"] = wire
    step = CuStep(shot_id=shot_id, member="integration", args=args)
    return action, IntegrationView(step, f"{req.capability}.{op}")
