"""A failed run's root cause, from what the run left behind (docs/launch.md § V fix loop: perception,
grounding, action, planning, gate, timing, environment). A first guess for the human, not a verdict: the
record keeps the evidence. First match wins, in this order:

1. environment: a setup step failed, a check couldn't read the state, hc refused to start (exit 2-10, 12,
   18), Live wasn't armed ("Rehearsing instead."), the client was lost (6) or a stop came (15), the budget.
2. timing: the harness hit the scenario's timeout.
3. gate: a step the gate denied, or a must-confirm card that was declined or got no answer.
4. action: an act that failed (`no_effect`, `ax_error`, `unsupported`, `timeout`).
5. grounding: an act on the wrong thing (`mismatch`, `stale`, or refused `wrong_app` / `focus_changed` /
   `unreachable` / `stale`); no window came (17).
6. planning: the task ended `no_progress`, `capped`, `no_actions`, `could_not` or `partly`, or the planner
   failed (11).
7. perception: the agent ended `done` (or re-planned on a stale view) but the end state is wrong.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

CAUSES = ("perception", "grounding", "action", "planning", "gate", "timing", "environment", "unknown")
START_REFUSALS = frozenset({2, 3, 4, 5, 7, 8, 9, 10, 12, 14, 16, 18})
ACTION_FAILS = frozenset({"no_effect", "ax_error", "unsupported", "timeout"})
GROUNDING = frozenset({"mismatch", "stale", "wrong_app", "focus_changed", "unreachable"})
PLANNING_ENDS = frozenset({"no_progress", "capped", "no_actions", "could_not", "partly"})
NOT_ARMED = "Rehearsing instead."


@dataclass(frozen=True, slots=True)
class Facts:
    setup_ok: bool
    exit_code: int | None
    timed_out: bool
    stderr: str
    steps: Sequence[Mapping[str, Any]]
    check_status: Sequence[str]  # "pass" / "fail" / "error" per check
    budget_stopped: bool = False


@dataclass(frozen=True, slots=True)
class Cause:
    cause: str
    why: str


def _ends(steps: Iterable[Mapping[str, Any]]) -> list[str]:
    return [str(r.get("end")) for r in steps if r.get("kind") == "end"]


def classify(f: Facts) -> Cause:
    steps = [r for r in f.steps if r.get("kind") == "step"]
    if not f.setup_ok:
        return Cause("environment", "a setup step failed")
    if f.budget_stopped:
        return Cause("environment", "stopped by the budget")
    if "error" in f.check_status:
        return Cause("environment", "a check couldn't read the end state")
    if f.exit_code in START_REFUSALS:
        return Cause("environment", f"hc refused to start (exit {f.exit_code})")
    if NOT_ARMED in f.stderr:
        return Cause("environment", "Live wasn't armed (the run rehearsed)")
    if f.exit_code in (6, 15):
        return Cause("environment", f"client lost or stop (exit {f.exit_code})")
    if f.timed_out:
        return Cause("timing", "the scenario timed out")
    for r in steps:
        if r.get("gate") == "deny" or r.get("event") == "denied":
            rules = ",".join(r.get("rules") or []) or "no rule id"
            return Cause("gate", f"step {r.get('step')} {r.get('verb')} denied ({rules})")
        if r.get("gate") == "confirm_must" and r.get("status") in ("refused", "no_answer", None):
            return Cause("gate", f"step {r.get('step')} {r.get('verb')} asked and wasn't approved")
    for r in steps:
        if r.get("status") == "failed" and r.get("reason") in ACTION_FAILS:
            return Cause("action", f"step {r.get('step')} {r.get('verb')} failed {r.get('reason')}")
    for r in steps:
        if r.get("status") in ("failed", "refused") and r.get("reason") in GROUNDING:
            return Cause(
                "grounding", f"step {r.get('step')} {r.get('verb')} {r.get('status')} {r.get('reason')}"
            )
    if f.exit_code == 17:
        return Cause("grounding", "no window came (exit 17)")
    ends = _ends(f.steps)
    planned = [e for e in ends if e in PLANNING_ENDS]
    if planned:
        return Cause("planning", f"the task ended {planned[-1]}")
    if f.exit_code == 11:
        return Cause("planning", "the planner failed (exit 11)")
    if "fail" in f.check_status:
        if "done" in ends:
            return Cause("perception", "the agent said done but the end state is wrong")
        stale = [r for r in f.steps if r.get("kind") == "replan" and r.get("why") in ("stale", "changed")]
        if stale:
            return Cause("perception", f"{len(stale)} re-plans on a changed view; end state wrong")
        return Cause("perception", "the end state is wrong")
    return Cause("unknown", "no signal in the steps log")
