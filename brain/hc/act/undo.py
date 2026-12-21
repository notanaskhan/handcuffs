"""The undo command's pure part (F063, docs/sprints/F063.md § 0.1-0.2, Rev 2 V3/V4; ADR 0059, ADR 0048 § 3).

`pick` → `plan` → (the session submits the Action through the gate) → `settle`:
- pick: the agent's newest journal candidate; only `applied` goes on, else a fixed cause;
- plan: re-verify on a fresh observation (same bundle id and pid, the journaled fingerprint exactly once, a
  text role, not secure), then re-read: a complete value must hold the typed text at the journaled range
  (UTF-16 units, byte for byte), else `changed` and no Action. An unknown or possibly capped value is left to
  the client's `expect` check. The one Action is a `put` with `at = "range"` (wire `replace_range`), built
  only here;
- recheck: right before the submit, the entry is still applied and still the newest candidate;
- settle: the target follows the undo act's own journal entry (applied → undone; uncertain or pending →
  uncertain; anything else unchanged).
No I/O, no logging, no await. Text is never put in a repr or a cause.
"""

from dataclasses import dataclass

from hc.act.journal import APPLIED as APPLIED  # re-exported: hc.session reads the journal only through here
from hc.act.journal import BLOCKED, UNDONE, UndoJournal, utf16_units
from hc.act.journal import NOT_APPLIED as NOT_APPLIED
from hc.act.journal import PENDING as PENDING
from hc.act.journal import PER_AGENT_CAP as PER_AGENT_CAP
from hc.act.journal import UNCERTAIN as UNCERTAIN
from hc.act.journal import Entry as Entry
from hc.core.action import Action, Verb
from hc.core.ids import ActionId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.safety.intent import EDITABLE_ROLES
from hc.wire.observe import ObservationBody

NOTHING, UNSURE, BLOCKED_CAUSE = "nothing", "uncertain", "blocked"
APP_CHANGED, FIELD_GONE, CHANGED, UNREACHABLE, MOVED_ON = (
    "app_changed", "field_gone", "changed", "unreachable", "moved_on"
)  # fmt: skip
CAUSES = frozenset({NOTHING, UNSURE, BLOCKED_CAUSE, APP_CHANGED, FIELD_GONE, CHANGED, UNREACHABLE, MOVED_ON})
VALUE_CAP = 2000  # the walker's value cap in Unicode scalars (WalkNormalize.textCap): at it, maybe cut


@dataclass(frozen=True, slots=True)
class Refusal:
    cause: str

    def __post_init__(self) -> None:
        if self.cause not in CAUSES:
            raise ValueError("unknown undo cause")


def pick(journal: UndoJournal, agent: str) -> Entry | Refusal:
    entry = journal.candidate(agent)
    if entry is None:
        return Refusal(NOTHING)
    if entry.status == BLOCKED:
        return Refusal(BLOCKED_CAUSE)
    if entry.status != APPLIED or entry.op != "insert" or entry.location is None or entry.length is None:
        return Refusal(UNSURE)
    return entry


def recheck(journal: UndoJournal, entry: Entry) -> Refusal | None:
    """Rev 2 V4: still applied and still the newest candidate (no await may sit between this and submit)."""
    newest = journal.candidate(entry.agent)
    if newest is None or newest.action_id != entry.action_id:
        return Refusal(MOVED_ON)
    if newest.status == BLOCKED:
        return Refusal(BLOCKED_CAUSE)
    return None if newest.status == APPLIED else Refusal(UNSURE)


def plan(
    entry: Entry, body: ObservationBody, *, agent: AgentRef, app_name: str, turn: TurnId
) -> Action | Refusal:
    if str(agent.id) != entry.agent or entry.location is None or entry.length is None:
        return Refusal(NOTHING)
    if body.reach != "ok":
        return Refusal(UNREACHABLE)
    if body.app.bundle_id != entry.bundle_id or body.app.pid != entry.pid:
        return Refusal(APP_CHANGED)
    rows = [e for e in body.elements if e.fingerprint == entry.fingerprint]
    if len(rows) != 1 or rows[0].secure or rows[0].role not in EDITABLE_ROLES:
        return Refusal(FIELD_GONE)
    row = rows[0]
    complete = row.value is not None and len(row.value) < VALUE_CAP
    if complete and not _holds(row.value or "", entry.new_text, entry.location, entry.length):
        return Refusal(CHANGED)
    return Action(id=ActionId.new(), agent=agent,
                  app=AppRef(bundle_id=entry.bundle_id, pid=entry.pid, name=app_name), verb=Verb.PUT,
                  target=row.ref, turn=turn, line_no=1,
                  args={"text": "", "at": "range", "location": entry.location, "length": entry.length,
                        "expect": entry.new_text})  # fmt: skip


def own_status(journal: UndoJournal, agent: str, action_id: str) -> str | None:
    found = journal.find(agent, action_id)
    return None if found is None else found.status


def settle(journal: UndoJournal, entry: Entry, own: str | None) -> None:
    """The target from the undo act's own entry status; `mark` moves it only from applied."""
    if own == APPLIED:
        journal.mark(entry.agent, entry.action_id, UNDONE)
    elif own in (UNCERTAIN, PENDING):
        journal.mark(entry.agent, entry.action_id, UNCERTAIN)


def shown_count(text: str) -> int:
    """What the user is told: code points (an emoji is one), never UTF-16 units (Rev 2 V12)."""
    return len(text)


def _holds(value: str, typed: str, location: int, length: int) -> bool:
    units = value.encode("utf-16-le", "surrogatepass")
    if length != utf16_units(typed) or location + length > len(units) // 2:
        return False
    return units[2 * location : 2 * (location + length)] == typed.encode("utf-16-le", "surrogatepass")
