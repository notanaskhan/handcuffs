"""Speed report (ADR 0086, docs/general-agent.md § 6 targets): p50 / p90 from the local steps log.

`python -m hc.cu.speed_report [dir]` (`make speed-report`) reads ~/Library/Logs/handcuffs/steps-*.jsonl
(read-only, local; nothing is sent anywhere) and prints:
- end of speech -> first action per model role: tasks, pass rate (the run's `end` is `done`), p50 / p90 ms,
  how many acted before the end of speech (early), and mean cost. The task starts when the final transcript
  arrives, so `first_action_ms` is measured from the end of speech; an action that landed while the user was
  still speaking (`early_ms`, act on partial speech) counts as minus that many ms;
- per-step time (hit-test + act ms of steps the client did) by route: custom tool (launch, open_url, media,
  window, files...), pixel click, other pointer, keyboard.
Old lines without `role` are the planner's (before ADR 0086 there was only that one).
"""

import json
import sys
from collections import defaultdict
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from hc.cu.actions import CLICKS, POINTER
from hc.cu.extras import NAMES as CUSTOM

DEFAULT_DIR = Path.home() / "Library/Logs/handcuffs"
ROUTES = ("custom tool", "pixel click", "other pointer", "keyboard")


def records(directory: Path) -> Iterator[dict[str, Any]]:
    for path in sorted(directory.glob("steps-*.jsonl")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            try:
                got = json.loads(line)
            except ValueError:
                continue
            if isinstance(got, dict):
                yield got


def percentile(values: list[int], pct: float) -> int | None:
    """Nearest rank."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, min(len(ordered), -(-len(ordered) * pct // 100)))
    return ordered[int(rank) - 1]


def route(member: object) -> str:
    if member in CUSTOM:
        return "custom tool"
    if member in CLICKS:
        return "pixel click"
    if member in POINTER:
        return "other pointer"
    return "keyboard"


def _int(record: dict[str, Any], key: str) -> int:
    value = record.get(key)
    return value if type(value) is int else 0


def first_action(end: dict[str, Any]) -> int | None:
    """End of speech -> first action (ms; negative: before the end), or None when nothing acted."""
    early = _int(end, "early_ms")
    if early > 0:
        return -early
    first = _int(end, "first_action_ms")
    return first if first > 0 else None


def summarize(lines: Iterable[dict[str, Any]]) -> dict[str, Any]:
    ends: dict[str, str] = {}
    tasks: list[dict[str, Any]] = []
    steps: dict[str, list[int]] = defaultdict(list)
    for rec in lines:
        kind = rec.get("kind")
        if kind == "end" and isinstance(rec.get("run"), str):
            ends[rec["run"]] = str(rec.get("end"))
        elif kind == "cu_end":
            tasks.append(rec)
        elif kind == "cu_step" and rec.get("status") == "done":
            steps[route(rec.get("member"))].append(_int(rec, "hit_ms") + _int(rec, "act_ms"))
    roles: dict[str, dict[str, Any]] = {}
    for rec in tasks:
        named = rec.get("role")
        role = named if isinstance(named, str) and named in ("fast", "planner", "recovery") else "planner"
        for name in (role, "all"):
            row = roles.setdefault(name, {"tasks": 0, "passed": 0, "first": [], "early": 0, "cost": 0})
            row["tasks"] += 1
            row["passed"] += ends.get(str(rec.get("run"))) == "done"
            got = first_action(rec)
            if got is not None:
                row["first"].append(got)
            row["early"] += _int(rec, "early_ms") > 0
            row["cost"] += _int(rec, "cost_micro_usd")
    return {"roles": roles, "steps": dict(steps)}


def _ms(value: int | None) -> str:
    return "-" if value is None else str(value)


def render(summary: dict[str, Any]) -> str:
    out = ["End of speech -> first action (ms; negative = acted while the user was speaking)",
           f"{'role':<10}{'tasks':>6}{'pass':>7}{'p50':>8}{'p90':>8}{'early':>7}{'¢/task':>8}"]  # fmt: skip
    roles = summary["roles"]
    for name in ("planner", "recovery", "fast", "all"):
        row = roles.get(name)
        if row is None:
            continue
        rate = f"{100 * row['passed'] // max(1, row['tasks'])}%"
        cents = row["cost"] / 10_000 / max(1, row["tasks"])
        out.append(f"{name:<10}{row['tasks']:>6}{rate:>7}{_ms(percentile(row['first'], 50)):>8}"
                   f"{_ms(percentile(row['first'], 90)):>8}{row['early']:>7}{cents:>8.2f}")  # fmt: skip
    if not roles:
        out.append("(no computer-use tasks in the log)")
    out += ["", "Per step, hit-test + act (ms), steps the client did",
            f"{'route':<15}{'steps':>6}{'p50':>8}{'p90':>8}"]  # fmt: skip
    for name in ROUTES:
        values = summary["steps"].get(name, [])
        p50, p90 = _ms(percentile(values, 50)), _ms(percentile(values, 90))
        out.append(f"{name:<15}{len(values):>6}{p50:>8}{p90:>8}")
    return "\n".join(out)


def main(argv: list[str]) -> int:
    directory = Path(argv[0]) if argv else DEFAULT_DIR
    print(render(summarize(records(directory))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
