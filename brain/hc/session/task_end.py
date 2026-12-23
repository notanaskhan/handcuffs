"""F068 the end of a task (docs/sprints/F068.md D3, D4): one human line, done / partly done / could not /
paused, with the model's text (escaped) and what changed per app, and one `task_end` JSON record (ids,
closed enums and integers only: never model, screen or task text).

Done vs partly (F092): `done` only when the model said done and no step of this run is `couldn't check`
(Judged.UNVERIFIED that isn't a posted key with no read-back, e.g. a step_done `unsure`); the step cap is
always partly done; `fail` is could not. Per-app changes come from the run's outcome records.
"""

import json
from collections import Counter
from enum import StrEnum
from typing import Any

from hc.core.printable import safe_text
from hc.session.outcome import Cause
from hc.session.outcome_log import LABELS, Judged, StepRecord, category
from hc.session.task_loop import shown

PAUSED_ASK = "paused: waiting for your answer, and this run can't take one. Nothing more was done."
_NAMES = dict(LABELS)


class End(StrEnum):
    DONE = "done"
    PARTLY = "partly"
    COULD_NOT = "could_not"
    PAUSED = "paused"


_HEAD = {End.DONE: "done", End.PARTLY: "partly done", End.COULD_NOT: "could not", End.PAUSED: "paused"}


def verdict(records: list[StepRecord]) -> End:
    """The model said done: done, unless a step couldn't be checked (never counted done, F092)."""
    unsure = any(r.judged is Judged.UNVERIFIED and r.outcome.cause is not Cause.NO_READBACK for r in records)
    return End.PARTLY if unsure else End.DONE


def finish(session: Any, io: Any, tag: str, progress: Any, end: End, *, said: str | None = None,
           capped: int | None = None) -> None:  # fmt: skip
    """Print the task's end line and record. `said`: the model's done / fail text (None: none shown)."""
    records = session.outcomes.run_records(str(session.agent.id))
    apps: dict[str, Counter[str]] = {}
    for rec in records:
        apps.setdefault(rec.app, Counter())[category(rec)] += 1
    if capped is not None:
        body = f"stopped after {capped} steps."
    else:
        body = f"{shown(said)}." if said is not None else ""
    names = getattr(progress, "names", {})
    line = f"{tag} {_HEAD[end]}: {body}".rstrip() + f" Changed: {_changes(apps, names)}."
    answered = getattr(io, "answered", None)
    if callable(answered) and said is not None and capped is None and end in (End.DONE, End.PARTLY):
        answered(shown(said))  # launch v0.1: the app's answer line (app channel 1.12); never in the record
    io.out(line)
    record = {"event": "task_end", "agent": str(session.agent.id), "end": end.value, "steps": progress.steps,
              "turns": progress.turns, "apps": {app: dict(c) for app, c in apps.items()}}  # fmt: skip
    io.out(json.dumps(record, sort_keys=True, ensure_ascii=True, separators=(",", ":")))


def _changes(apps: dict[str, Counter[str]], names: dict[str, str]) -> str:
    if not apps:
        return "nothing checked"
    parts = []
    for app, counts in apps.items():
        kinds = ", ".join(f"{counts[key]} {_NAMES[key]}" for key, _ in LABELS if counts[key])
        parts.append(f"{safe_text(names.get(app.casefold(), app), 40)}: {kinds}")
    return "; ".join(parts)
