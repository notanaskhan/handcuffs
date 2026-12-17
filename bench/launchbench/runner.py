"""F139 runner: measure every built row (under one timeout), run the structural checks, print the table and
write bench/results/launch.json (+ launch.md on success). Called by bench/launch.py once the offline guard is
on; never called before that. A failure after the guard writes the JSON with "failed" and no Markdown.
"""

import asyncio
import datetime
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from launchbench import machine, report, rows, rows_dispatch, rows_stop, rows_warm, stats
from launchbench.profile import LABEL, LOCAL_SYNTHETIC

BENCH_TIMEOUT_S = 60.0


@dataclass
class Settings:
    rounds: int
    samples: int
    runs: int
    out: Path
    root: Path
    features: Path


@dataclass
class Hooks:
    """Test seams only (never reachable from the command line)."""

    timeout_s: float = BENCH_TIMEOUT_S
    close_after_reply: bool = False
    stop_provider: Any = None
    dispatch_timer: Any = None
    getloadavg: Any = None
    sysctl: Any = None
    measured: dict[str, dict[str, Any]] = field(default_factory=dict)


async def _measure(s: Settings, hooks: Hooks, directory: Path, measured: dict[str, dict[str, Any]]) -> None:
    measured.update(await rows_warm.measure(directory, LOCAL_SYNTHETIC, rounds=s.rounds, runs=s.runs,
                                            close_after_reply=hooks.close_after_reply))  # fmt: skip
    stop_kw = {} if hooks.stop_provider is None else {"make_provider": hooks.stop_provider}
    measured.update(await rows_stop.measure(samples=s.samples, runs=s.runs, **stop_kw))
    timer_kw = {} if hooks.dispatch_timer is None else {"timer": hooks.dispatch_timer}
    measured.update(await rows_dispatch.measure(samples=s.samples, runs=s.runs, **timer_kw))


async def measure(s: Settings, hooks: Hooks) -> tuple[dict[str, dict[str, Any]], str | None]:
    measured = hooks.measured
    with tempfile.TemporaryDirectory(prefix="hcb") as tmp:  # short: AF_UNIX paths stay under 104 bytes
        try:
            async with asyncio.timeout(hooks.timeout_s):
                await _measure(s, hooks, Path(tmp), measured)
        except TimeoutError:
            return measured, "timeout"
        except Exception as err:  # reported by type only, never a message
            return measured, f"error ({type(err).__name__})"
    return measured, check(measured)


def check(measured: dict[str, dict[str, Any]]) -> str | None:
    """The structural checks: the first one that fails, or None."""
    cold, warm = measured["ttft_cold_fake"], measured["ttft_warm_fake"]
    if warm["p50_ms"] >= cold["p50_ms"]:
        return "warm not faster than cold"
    if any(measured[f"ttft_warm_{c}"]["counts"]["turn_new_connections"] for c in ("fake", "wall")):
        return "warm turn opened a connection"
    stop = measured["stop_handled"]["counts"]
    if stop["chunks_after_stop"] or stop["events_after_stop"] or stop["running_after"] or stop["acts"]:
        return "event after stop"
    per_action = measured["dispatch_per_action"]["counts"]
    if per_action["acts"]:
        return "act sent in the dispatch row"
    if per_action["failed_turns"] or per_action["planned"] != per_action["pairs"] * rows_dispatch.N:
        return "dispatch turn failed"
    return None


def warnings(measured: dict[str, dict[str, Any]], s: Settings, load_line: str | None) -> list[str]:
    out = [load_line] if load_line else []
    if measured["ttft_warm_wall"]["p50_ms"] >= measured["ttft_cold_wall"]["p50_ms"]:
        out.append(
            "warning: wall warm p50 is not below wall cold p50 (load can do this; the fake rows decide)"
        )
    f068 = rows.f068_warning(rows.passing(s.features))
    if f068:
        out.append(f068)
    return out


def run(s: Settings, hooks: Hooks | None = None) -> int:
    hooks = hooks or Hooks()
    load_kw = {} if hooks.getloadavg is None else {"getloadavg": hooks.getloadavg}
    info = machine.machine(hooks.sysctl or machine.sysctl_string)
    cores = info["cores"] or None
    before = machine.load(**load_kw)
    measured, failed = asyncio.run(measure(s, hooks))
    after = machine.load(**load_kw)
    load_line = stats.load_warning(before, after, cores)
    result: dict[str, Any] = {
        "schema": report.SCHEMA, "label": LABEL,
        "generated_at": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
        "commit": machine.git_commit(s.root), "machine": info,
        "versions": machine.versions(),
        "profile": {"name": LOCAL_SYNTHETIC.name, "connect_ms": LOCAL_SYNTHETIC.connect_ms,
                    "first_byte_ms": LOCAL_SYNTHETIC.first_byte_ms},
        "load": {"before": before, "after": after, "cores": cores, "warning": load_line is not None},
        "runs": s.runs, "rounds": s.rounds, "samples": s.samples, "rows": report.rows_of(measured),
    }  # fmt: skip
    json_path, md_path = s.out / "launch.json", s.out / "launch.md"
    if failed is not None:
        result["failed"] = failed
        json_path.write_text(report.to_json(result), encoding="utf-8")
        print(f"hc bench: failed: {failed} (partial results in {json_path.name})", file=sys.stderr)
        return 1
    print(report.table(result), end="")
    for line in warnings(measured, s, load_line):
        print(line)
    json_path.write_text(report.to_json(result), encoding="utf-8")
    md_path.write_text(report.markdown(result, load_line), encoding="utf-8")
    print(f"wrote {json_path.name} and {md_path.name} in {s.out}")
    return 0
