"""F139 row registry: fixed ids, fixed order, and what each number means (docs/sprints/F139.md).

`source` names the measuring group (rows_warm, rows_stop, rows_dispatch) or is None for a row whose feature
isn't built yet: it prints `not available yet (needs F...)`, never a number. Adding a row later: write a
`rows_<name>.py` group, set its `source`, add tests, and keep the id and the JSON shape.
"""

import json
from dataclasses import dataclass
from pathlib import Path

NOTES = {
    "ttft_fake": "= first_byte_ms + connect_ms × new connections; not measured latency",  # noqa: RUF001
    "ttft_wall": "connect_ms slept, first_byte_ms not slept",
    "stop_handled": "router's own stop span; brain side only",
    "stop_drained": "stop received → turn unwound; brain side only",
    "dispatch": "(t10 - t0) / 10; gate + dispatch only, not the F068 loop",
}
STOP_TARGET = "30 / 50 (stop → no input)"
STEP_TARGET = "40 / 80 (overhead per step)"


@dataclass(frozen=True, slots=True)
class Row:
    id: str
    title: str
    clock: str  # "fake", "wall" or "—" (not built)
    note: str
    needs: tuple[str, ...] = ()
    source: str | None = None
    target: str = "—"  # spec §7 target (real-world), p50 / p95 ms


ROWS: tuple[Row, ...] = (
    Row("ttft_cold_fake", "TTFT, cold connection", "fake", NOTES["ttft_fake"], source="warm"),
    Row("ttft_warm_fake", "TTFT, warm connection", "fake", NOTES["ttft_fake"], source="warm"),
    Row("ttft_cold_wall", "TTFT, cold connection", "wall", NOTES["ttft_wall"], source="warm"),
    Row("ttft_warm_wall", "TTFT, warm connection", "wall", NOTES["ttft_wall"], source="warm"),
    Row("stop_handled", "brain stop: wire stop handled", "wall", NOTES["stop_handled"], source="stop",
        target=STOP_TARGET),
    Row("stop_drained", "brain stop: running turn unwound", "wall", NOTES["stop_drained"], source="stop",
        target=STOP_TARGET),
    Row("dispatch_per_action", "dispatch overhead per action", "wall", NOTES["dispatch"], source="dispatch",
        target=STEP_TARGET),
    Row("step_overhead", "brain overhead per step (turn loop)", "—", "", ("F068",), target=STEP_TARGET),
    Row("replay_first_run", "first run of a task (planner)", "—", "", ("F150",)),
    Row("replay_run", "replay of the same task", "—", "", ("F150",)),
    Row("replay_model_calls", "model calls during a replay", "—", "", ("F147", "F150")),
)  # fmt: skip


def by_id(row_id: str) -> Row:
    return next(row for row in ROWS if row.id == row_id)


def not_available(row: Row) -> str:
    return f"not available yet (needs {' + '.join(row.needs)})"


def passing(features: Path) -> frozenset[str]:
    """Ids with `passes: true` in features.json (read only). A missing or broken file: none."""
    try:
        data = json.loads(features.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return frozenset()
    items = data if isinstance(data, list) else data.get("features", []) if isinstance(data, dict) else []
    return frozenset(f["id"] for f in items if isinstance(f, dict) and f.get("passes") is True and "id" in f)


def stale_placeholders(done: frozenset[str], rows: tuple[Row, ...] = ROWS) -> list[str]:
    """F150 passes but a replay row is still a placeholder: one fix-it line per row."""
    if "F150" not in done:
        return []
    return [f"F150 passes but bench row {row.id} is still a placeholder. Fix: add its measure "
            '(docs/sprints/F139.md "Rows that aren\'t built yet").'
            for row in rows if row.id.startswith("replay_") and row.source is None]  # fmt: skip


def f068_warning(done: frozenset[str], rows: tuple[Row, ...] = ROWS) -> str | None:
    row = next(r for r in rows if r.id == "step_overhead")
    if "F068" in done and row.source is None:
        return (
            "warning: F068 passes but the step_overhead row is still a placeholder; add it (F139 hand-off)."
        )
    return None
