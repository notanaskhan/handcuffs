"""ADR 0086: the local speed report (p50 / p90 end of speech -> first action per role, per-step time by
route) from the steps log. Read-only, offline."""

import json
from pathlib import Path

from hc.cu import speed_report as report


def write(directory: Path, *rows: dict[str, object]) -> None:
    (directory / "steps-20261225.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")


def end(run: str, how: str = "done") -> dict[str, object]:
    return {"kind": "end", "run": run, "end": how}


def cu_end(run: str, first: int, early: int = 0, role: str | None = None) -> dict[str, object]:
    row: dict[str, object] = {"kind": "cu_end", "run": run, "first_action_ms": first, "early_ms": early,
                              "cost_micro_usd": 10_000}  # fmt: skip
    if role is not None:
        row["role"] = role
    return row


def step(member: str, hit: int, act: int, status: str = "done") -> dict[str, object]:
    return {"kind": "cu_step", "member": member, "hit_ms": hit, "act_ms": act, "status": status}


def test_percentiles_are_nearest_rank() -> None:
    assert report.percentile([], 50) is None
    assert report.percentile([5], 90) == 5
    values = list(range(1, 11))
    assert report.percentile(values, 50) == 5 and report.percentile(values, 90) == 9


def test_the_report_reads_roles_pass_rates_early_actions_and_routes(tmp_path: Path) -> None:
    write(tmp_path,
          end("a" * 16), cu_end("a" * 16, 800),  # an old line: the planner's
          end("b" * 16, "could_not"), cu_end("b" * 16, 1200, role="planner"),
          end("c" * 16), cu_end("c" * 16, 0, early=300, role="planner"),
          end("d" * 16), cu_end("d" * 16, 2500, role="recovery"),
          cu_end("e" * 16, 0, role="planner"),  # nothing acted: no first-action sample
          step("launch", 0, 120), step("open_url", 0, 80), step("left_click", 40, 30),
          step("double_click", 50, 30), step("scroll", 10, 10), step("type", 20, 60),
          step("left_click", 40, 30, status="failed"))  # fmt: skip
    got = report.summarize(report.records(tmp_path))
    planner, recovery, all_ = got["roles"]["planner"], got["roles"]["recovery"], got["roles"]["all"]
    assert planner["tasks"] == 4 and planner["passed"] == 2 and sorted(planner["first"]) == [-300, 800, 1200]
    assert planner["early"] == 1 and recovery["tasks"] == 1 and recovery["passed"] == 1
    assert all_["tasks"] == 5
    assert got["steps"] == {"custom tool": [120, 80], "pixel click": [70, 80], "other pointer": [20],
                            "keyboard": [80]}  # fmt: skip
    text = report.render(got)
    assert "planner" in text and "recovery" in text and "pixel click" in text and "800" in text
    assert "50%" in text  # planner pass rate


def test_an_empty_or_missing_log_still_prints(tmp_path: Path) -> None:
    assert "no computer-use tasks" in report.render(report.summarize(report.records(tmp_path / "none")))
    assert report.main([str(tmp_path)]) == 0
