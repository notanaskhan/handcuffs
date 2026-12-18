"""The session's step outcomes and per-app failure counters (F061, ADR 0047; docs/sprints/F061.md D7-D8,
Rev 2 § 11.4, 11.9).

One `OutcomeLog` per Session, in memory only (never written to disk). It survives `end_turn`. A record holds
ids, the verb and closed enums: no label, value, title or read-back text.
- counters per (agent id, bundle id): records per kind, and `consecutive`: failed or unverifiable in a row,
  reset only by a checked step; a refused step and a posted key with no read-back (`no_readback`) neither
  count nor reset. F067 reads `consecutive`.
- the run summary (`summary_lines`): one fixed human line and one JSON record per run, over this run's records
  of one agent. F068 owns done / partly / could not; this line never claims a step done.
"""

import json
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum

from hc.core.action import Verb
from hc.session.outcome import Cause, Kind, StepOutcome

SOURCES = (None, "heuristic", "model", "default")
COUNTED = (Kind.FAILED, Kind.UNVERIFIABLE)  # toward `consecutive` (a posted key with no read-back aside)


class Judged(StrEnum):
    CHECKED = "checked"  # verified by the client's read-back: the only way to "checked"
    JUDGED_DONE = "judged_done"  # unverifiable, and the step_done check said done (never "checked")
    UNVERIFIED = "unverified"  # unverifiable, and no check said done or not done (incl. `unsure`)
    NOT_DONE = "not_done"
    REFUSED = "refused"


@dataclass(frozen=True, slots=True, kw_only=True)
class StepRecord:
    action_id: str
    agent: str
    app: str  # the bundle id
    verb: Verb
    outcome: StepOutcome
    judged: Judged
    judged_source: str | None  # heuristic | model | default, or None when no check ran

    def __post_init__(self) -> None:
        for name in ("action_id", "agent", "app"):
            if type(getattr(self, name)) is not str:
                raise TypeError(f"StepRecord.{name} must be a str")
        if type(self.verb) is not Verb or type(self.outcome) is not StepOutcome:
            raise TypeError("StepRecord takes a Verb and a StepOutcome")
        if type(self.judged) is not Judged:
            raise TypeError("StepRecord takes a Verb, a StepOutcome and a Judged")
        if self.judged_source not in SOURCES:
            raise ValueError("StepRecord.judged_source must be heuristic, model, default or None")


Key = tuple[str, str]


class OutcomeLog:
    def __init__(self) -> None:
        self._records: list[StepRecord] = []
        self._seen: set[str] = set()
        self._counts: dict[Key, Counter[str]] = {}
        self._consecutive: dict[Key, int] = {}
        self._run_start = 0
        self._summarised = False

    def begin_run(self) -> None:
        """A new `hc run`: its summary covers the records from here on; the counters stay."""
        self._run_start = len(self._records)
        self._summarised = False

    def record(self, rec: StepRecord) -> bool:
        """Store one step's record; a second record for the same action id is ignored (False)."""
        if type(rec) is not StepRecord:
            raise TypeError("record() needs a StepRecord")
        if rec.action_id in self._seen:
            return False
        self._seen.add(rec.action_id)
        self._records.append(rec)
        key = (rec.agent, rec.app)
        self._counts.setdefault(key, Counter())[rec.outcome.kind.value] += 1
        if rec.judged is Judged.CHECKED:
            self._consecutive[key] = 0
        elif rec.outcome.kind in COUNTED and rec.outcome.cause is not Cause.NO_READBACK:
            self._consecutive[key] = self._consecutive.get(key, 0) + 1
        return True

    def counts(self, agent: str, app: str) -> dict[str, int]:
        return dict(self._counts.get((agent, app), {}))

    def consecutive(self, agent: str, app: str) -> int:
        return self._consecutive.get((agent, app), 0)

    def run_records(self, agent: str) -> list[StepRecord]:
        return [r for r in self._records[self._run_start :] if r.agent == agent]

    def take_summary_turn(self) -> bool:
        """True once per run: the caller prints the summary then."""
        if self._summarised:
            return False
        self._summarised = True
        return True


LABELS = (
    ("checked", "checked"),
    ("judged_done", "judged done (not checked)"),
    ("unverified", "couldn't check"),
    ("sent_not_checked", "sent, not checked"),
    ("not_done", "not done"),
    ("refused", "refused"),
)


def _category(rec: StepRecord) -> str:
    if rec.outcome.cause is Cause.NO_READBACK and rec.judged is Judged.UNVERIFIED:
        return "sent_not_checked"
    return rec.judged.value


def summary_lines(log: OutcomeLog, agent: str, tag: str) -> tuple[str, str] | None:
    """This run's summary for `agent`: the human line and the JSON record; None with no records."""
    records = log.run_records(agent)
    if not records:
        return None
    totals = Counter(_category(r) for r in records)
    parts = [f"{totals[key]} {label}" for key, label in LABELS if totals[key]]
    apps: dict[str, Counter[str]] = {}
    for r in records:
        apps.setdefault(r.app, Counter())[r.outcome.kind.value] += 1
    data: dict[str, object] = {"event": "summary", "agent": agent}
    data.update({key: totals[key] for key, _ in LABELS})
    data["apps"] = {app: dict(c) for app, c in apps.items()}
    record = json.dumps(data, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return f"{tag} steps: " + "; ".join(parts), record
