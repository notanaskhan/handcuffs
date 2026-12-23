"""The run report (report.md + report.json beside the records): live pass rate per level, n/N per scenario,
each failure with its root-cause guess and record folder, and spend. A level counts as signed off only when
every scenario in it has ≥ 10 runs at ≥ 9/10 (docs/launch.md § V)."""

import json
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

SIGN_OFF_RUNS = 10
SIGN_OFF_RATE = 0.9
ESTIMATED = " · some estimated at the fallback price"


def summarize(
    records: Sequence[Mapping[str, Any]], *, limit_usd: float | None = None, stopped: str | None = None
) -> dict[str, Any]:
    by_scenario: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for r in records:
        by_scenario[str(r["scenario"])].append(r)
    scenarios = {}
    levels: dict[int, dict[str, Any]] = {}
    for sid, runs in sorted(by_scenario.items()):
        level = int(runs[0]["level"])
        passed = sum(1 for r in runs if r.get("passed"))
        scenarios[sid] = {
            "level": level,
            "passed": passed,
            "runs": len(runs),
            "rate": round(passed / len(runs), 3),
        }
        lv = levels.setdefault(level, {"passed": 0, "runs": 0, "scenarios": [], "signed_off": True})
        lv["passed"] += passed
        lv["runs"] += len(runs)
        lv["scenarios"].append(sid)
        if len(runs) < SIGN_OFF_RUNS or passed / len(runs) < SIGN_OFF_RATE:
            lv["signed_off"] = False
    for lv in levels.values():
        lv["rate"] = round(lv["passed"] / lv["runs"], 3) if lv["runs"] else 0.0
    failures = [
        {
            "scenario": r["scenario"],
            "attempt": r["attempt"],
            "cause": r.get("cause") or "unknown",
            "why": r.get("why", ""),
            "record": r.get("_path", ""),
        }
        for r in records
        if not r.get("passed")
    ]
    costs = [float(r.get("cost_usd") or 0.0) for r in records]
    spend = {
        "total_usd": round(sum(costs), 4),
        "runs": len(costs),
        "per_run_usd": round(sum(costs) / len(costs), 4) if costs else 0.0,
        "estimated": any(r.get("cost_estimated") for r in records),
        "limit_usd": limit_usd,
        "stopped": stopped,
    }
    return {
        "levels": {str(k): v for k, v in sorted(levels.items())},
        "scenarios": scenarios,
        "failures": failures,
        "causes": dict(Counter(f["cause"] for f in failures)),
        "spend": spend,
    }


def markdown(summary: Mapping[str, Any]) -> str:
    lines = ["# Live run report", "", "| Level | Pass | Rate | Signed off |", "|---|---|---|---|"]
    for level, lv in summary["levels"].items():
        lines.append(
            f"| {level} | {lv['passed']}/{lv['runs']} | {lv['rate']:.0%} | "
            f"{'yes' if lv['signed_off'] else 'no'} |"
        )
    lines += ["", "| Scenario | Level | n/N |", "|---|---|---|"]
    for sid, s in summary["scenarios"].items():
        lines.append(f"| {sid} | {s['level']} | {s['passed']}/{s['runs']} |")
    if summary["failures"]:
        lines += ["", "## Failures", ""]
        lines += [
            f"- {f['scenario']} #{f['attempt']}: **{f['cause']}**: {f['why']} ({f['record']})"
            for f in summary["failures"]
        ]
        lines += ["", "Causes: " + ", ".join(f"{k} {v}" for k, v in sorted(summary["causes"].items()))]
    sp = summary["spend"]
    limit = f" of ${sp['limit_usd']:.2f}" if sp["limit_usd"] is not None else ""
    lines += [
        "",
        "## Spend",
        "",
        f"${sp['total_usd']:.2f}{limit} over {sp['runs']} runs "
        f"(${sp['per_run_usd']:.3f} per run){ESTIMATED if sp['estimated'] else ''}",
    ]
    if sp["stopped"]:
        lines += ["", f"**Stopped early:** {sp['stopped']}"]
    return "\n".join(lines) + "\n"


def write(folder: Path, summary: Mapping[str, Any]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "report.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    path = folder / "report.md"
    path.write_text(markdown(summary), encoding="utf-8")
    return path
