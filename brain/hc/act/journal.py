"""Undo journal (F062, ADR 0048; docs/sprints/F062.md): every text change the agent makes, before it is made.

`ActSender.deliver` records an entry for each text act (`TEXT_OPS`) before the act is written, with no await
in between, and settles it exactly once from the act's outcome (F061's effect, mapped in
`hc.session.act_journal`):
- `applied`: read back verified, and the client proved where the text landed (`range`, checked here again);
- `not_applied`: the client guarantees nothing changed, or the act was never written;
- `uncertain`: anything that may have changed text without proof of where. F063 never undoes it.

Privacy (spec S-11/S-14, contract § 5): in memory only, per agent, per session; never written to disk,
logged, put in a span or crash output, never read for a prompt. This module does no I/O and has no logger;
the text fields are left out of every repr. An entry holds only what undo needs (pinned by a test).
Private mode: a journal latched to one app refuses any other app's act (the act is then not sent).

An `applied` range proves where the text was at write time only. F063 must re-observe, re-verify and re-read
the range before restoring (ADR 0048).

F063 (docs/sprints/F063.md, ADR 0059) adds what the undo command needs:
- `candidate`: the agent's newest insert/set entry that isn't not_applied or undone (never a replace_range,
  the undo's own act); `find`: one entry by action id;
- `mark`: only from `applied`, to `undone` (taken back), `uncertain` or `blocked`; anything else is ignored;
- P1: a keys act blocks every applied entry of its app instance (bundle id and pid), and every pending one
  once it settles applied, before anything else in `record`; it never refuses the keys act;
- a `replace_range` (the undo's own act) settles `applied` without a range.
"""

from dataclasses import dataclass, field, replace
from typing import Any

TEXT_OPS = frozenset({"insert", "set", "replace_range"})
NON_TEXT_OPS = frozenset({"press", "keys", "scroll", "pick", "launch"})
READ_BOUND = 20_000  # the client's value read bound (ActExecutor.readBackMax): no insertion point beyond it
TEXT_MAX = 2000  # the wire cap on act text (characters)
PER_AGENT_CAP = 32
PENDING, APPLIED, NOT_APPLIED, UNCERTAIN = "pending", "applied", "not_applied", "uncertain"
UNDONE, BLOCKED = "undone", "blocked"  # F063: taken back by undo; keys came after it (P1)
SETTLED = frozenset({APPLIED, NOT_APPLIED, UNCERTAIN})
MARKS = frozenset({UNDONE, UNCERTAIN, BLOCKED})
UNDOABLE_OPS = frozenset({"insert", "set"})  # never replace_range: there is no redo
KEYS_OP = "keys"
CAUSES = frozenset({"private", "full", "duplicate", "too_long", "bad_act"})


class JournalRefused(Exception):
    """A fixed cause only; never any text from the act."""

    def __init__(self, cause: str) -> None:
        self.cause = cause if cause in CAUSES else "bad_act"
        super().__init__(f"undo journal refused: {self.cause}")


@dataclass(frozen=True, slots=True)
class Entry:
    action_id: str
    agent: str
    bundle_id: str
    pid: int
    fingerprint: str
    op: str
    new_text: str = field(repr=False)
    old_text: str | None = field(repr=False)
    location: int | None  # UTF-16 units, proven at write time (applied only)
    length: int | None
    status: str
    ts_ns: int


def utf16_units(text: str) -> int:
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


class UndoJournal:
    """Per agent, newest last. Loop-thread only (ActSender delivers on the session loop)."""

    def __init__(self, private_app: str | None = None, per_agent_cap: int = PER_AGENT_CAP) -> None:
        self._private_app = private_app
        self._cap = per_agent_cap
        self._by_agent: dict[str, list[Entry]] = {}
        self.settle_ignored = 0  # counts only
        self.range_rejected = 0
        self.range_unexpected = 0
        self.mark_ignored = 0
        self._blocked_pending: set[tuple[str, str]] = (
            set()
        )  # P1: (agent, action id) of blocked pending entries

    @property
    def private_app(self) -> str | None:
        return self._private_app

    def __len__(self) -> int:
        return sum(len(entries) for entries in self._by_agent.values())

    def __repr__(self) -> str:
        return f"UndoJournal(agents={len(self._by_agent)}, entries={len(self)})"

    def record(self, act: Any, ts_ns: int) -> Entry | None:
        """A pending entry for a text act (None for any other op). JournalRefused: the act isn't sent."""
        body = act.body
        op = body.args.op
        if op == KEYS_OP:
            self._block(body.app)  # P1 (F063): first; never refuses the keys act
        if op not in TEXT_OPS:
            return None
        text = body.args.text
        if type(text) is not str or len(text) > TEXT_MAX:
            raise JournalRefused("too_long")
        if self._private_app is not None and body.app.bundle_id != self._private_app:
            raise JournalRefused("private")
        if body.app.pid is None or body.target is None:
            raise JournalRefused("bad_act")
        agent, action_id = str(act.agent), str(body.action_id)
        entries = self._by_agent.get(agent, [])
        if any(e.action_id == action_id for e in entries):
            raise JournalRefused("duplicate")
        if len(entries) >= self._cap:
            settled = next((i for i, e in enumerate(entries) if e.status != PENDING), None)
            if settled is None:
                raise JournalRefused("full")
            del entries[settled]
        entry = Entry(action_id=action_id, agent=agent, bundle_id=body.app.bundle_id, pid=body.app.pid,
                      fingerprint=body.target.fingerprint, op=op, new_text=text, old_text=None, location=None,
                      length=None, status=PENDING, ts_ns=ts_ns)  # fmt: skip
        entries.append(entry)
        self._by_agent[agent] = entries
        return entry

    def pending(self, agent: str, action_id: str) -> bool:
        found = self._find(agent, action_id)
        return found is not None and found[1].status == PENDING

    def settle(self, agent: str, action_id: str, status: str, range_: Any = None) -> Entry | None:
        """Once, only from pending. `applied` needs a proven insert range, else it is `uncertain`."""
        found = self._find(agent, action_id)
        if found is None or found[1].status != PENDING:
            self.settle_ignored += 1
            return None
        index, entry = found
        if status not in SETTLED:
            status = UNCERTAIN  # fail safe
        if status == APPLIED and (agent, action_id) in self._blocked_pending:
            self._blocked_pending.discard((agent, action_id))
            settled = replace(entry, status=BLOCKED)  # P1: keys came while it was in flight
        elif status == APPLIED and entry.op == "replace_range":
            settled = replace(entry, status=APPLIED)  # F063: the undo's own act; no range to prove
        elif status == APPLIED:
            proven = self._proven(entry, range_)
            if proven is None:
                self.range_rejected += 1
                settled = replace(entry, status=UNCERTAIN)
            else:
                settled = replace(entry, status=APPLIED, old_text="", location=proven[0], length=proven[1])
        else:
            settled = replace(entry, status=status)
        self._blocked_pending.discard((agent, action_id))
        self._by_agent[agent][index] = settled
        return settled

    def find(self, agent: str, action_id: str) -> Entry | None:
        found = self._find(agent, action_id)
        return None if found is None else found[1]

    def candidate(self, agent: str) -> Entry | None:
        """F063: the newest entry undo would consider (its status decides whether it can be undone)."""
        for entry in reversed(self._by_agent.get(agent, ())):
            if entry.op in UNDOABLE_OPS and entry.status not in (NOT_APPLIED, UNDONE):
                return entry
        return None

    def mark(self, agent: str, action_id: str, status: str) -> Entry | None:
        """F063: only an `applied` entry moves, to undone / uncertain / blocked; anything else is counted."""
        found = self._find(agent, action_id)
        if found is None or found[1].status != APPLIED or status not in MARKS:
            self.mark_ignored += 1
            return None
        index, entry = found
        marked = replace(entry, status=status)
        self._by_agent[agent][index] = marked
        return marked

    def _block(self, app: Any) -> None:
        """P1: every applied entry of this app instance becomes blocked; pending ones once they apply."""
        bundle, pid = getattr(app, "bundle_id", None), getattr(app, "pid", None)
        if type(bundle) is not str or type(pid) is not int:
            return
        for agent, entries in self._by_agent.items():
            for index, entry in enumerate(entries):
                if entry.bundle_id != bundle or entry.pid != pid:
                    continue
                if entry.status == APPLIED:
                    entries[index] = replace(entry, status=BLOCKED)
                elif entry.status == PENDING:
                    self._blocked_pending.add((agent, entry.action_id))

    def entries(self, agent: str) -> tuple[Entry, ...]:
        return tuple(self._by_agent.get(agent, ()))

    def clear(self) -> None:
        """The session's end."""
        self._by_agent.clear()
        self._blocked_pending.clear()

    def _find(self, agent: str, action_id: str) -> tuple[int, Entry] | None:
        for index, entry in enumerate(self._by_agent.get(agent, ())):
            if entry.action_id == action_id:
                return index, entry
        return None

    @staticmethod
    def _proven(entry: Entry, range_: Any) -> tuple[int, int] | None:
        """Rev 2 R11: the brain's own bounds on the client's range (an insert, inside the read bound, exactly
        the journaled text's UTF-16 length)."""
        if entry.op != "insert" or type(range_) is not tuple or len(range_) != 2:
            return None
        location, length = range_
        if type(location) is not int or type(length) is not int:
            return None
        if not 0 <= location <= READ_BOUND or length != utf16_units(entry.new_text):
            return None
        if location + length > READ_BOUND + 2 * TEXT_MAX:
            return None
        return location, length
