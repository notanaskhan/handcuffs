"""F139 row dispatch_per_action: the part of per-step brain overhead that exists today (wall clock).

It drives the existing, registered planner path (`run_once.run_turn`, via
tests/unit/session/run_support.turn):
a FakeProvider with no delays, a FakeLink that answers at once, Rehearsal. Each action goes through
Session.submit, the gate and the dispatcher's Rehearsal print; no act is ever sent.
Per action = (t(N taps + say) - t(say)) / N: setup, observation and parse costs cancel. A negative result
(noise larger than the signal) is kept as is, never clamped. Not the F068 loop: see step_overhead.
"""

import time
from collections.abc import Callable
from typing import Any

from hc.providers.fake import Text
from launchbench import stats
from launchbench.rows import NOTES
from unit.session.run_support import turn

N = 10
SAY = Text('say "done"\n')
TAP = Text("tap e1\n")
type Timer = Callable[[], int]


async def _timed(n: int, timer: Timer) -> tuple[int, dict[str, int]]:
    script = [TAP] * n + [SAY]
    start = timer()
    run = await turn(script)
    elapsed = timer() - start
    planned = [e for e in run.events if e["event"] == "planned" and e["verb"] == "tap"]
    gates = [e for e in planned if e.get("decision_id")]  # each event carries its gate decision's id
    return elapsed, {"planned": len(planned), "acts": run.link.types().count("act"), "gates": len(gates),
                     "code": run.code}  # fmt: skip


async def pair(timer: Timer = time.perf_counter_ns) -> tuple[float, dict[str, int]]:
    """One sample: per-action ms, and the N-tap turn's counts (gate decisions net of the say-only turn)."""
    base_ns, base = await _timed(0, timer)
    full_ns, full = await _timed(N, timer)
    counts = {"planned": full["planned"], "acts": full["acts"] + base["acts"], "gates": full["gates"],
              "failed_turns": int(full["code"] != 0) + int(base["code"] != 0)}  # fmt: skip
    return (full_ns - base_ns) / N / 1e6, counts


async def measure(
    *, samples: int, runs: int, timer: Timer = time.perf_counter_ns
) -> dict[str, dict[str, Any]]:
    values: list[list[float]] = []
    totals = {"planned": 0, "acts": 0, "gates": 0, "failed_turns": 0}
    for _ in range(runs):
        run: list[float] = []
        for _ in range(samples):
            ms, counts = await pair(timer)
            run.append(ms)
            for key in totals:
                totals[key] += counts[key]
        values.append(run)
    best, p50s = stats.best_of(values)
    notes = [NOTES["dispatch"]]
    if min(best) < 0:
        notes.append("negative: noise exceeds the signal")
    spread = stats.spread_note(p50s) if runs > 1 else None
    if spread:
        notes.append(spread)
    pairs = samples * runs
    note = "; ".join(notes)
    return {"dispatch_per_action": {"status": "ok", **stats.summary(best), "run_p50s": p50s, "note": note,
                                    "counts": {"pairs": pairs, "actions_per_turn": N, **totals}}}  # fmt: skip
