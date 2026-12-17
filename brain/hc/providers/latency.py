"""Latency results and the slow-model warning (F089, docs/sprints/F089.md section 4; ADR 0013).

Kept apart from `probe` so `hc run` can read cached results and warn without importing anything that
probes (guardrail tests/guardrails/no_probe.py).

Time per step is at least the probe's total (its answer is a few tokens). It warns over the job's target:
planner STEP_WARN_S, the spec section 7 p95 for "end of speech -> first action" with a cloud planner
(spec.md:124); decisions DECISION_WARN_S, the decision check's own timeout (decide/check.py:28), past which
a decision model just times out and the agent asks.
"""

from dataclasses import dataclass

from hc.core.printable import safe_text

__all__ = ["DECISION_WARN_S", "FIRST_CHUNK_TIMEOUT_S", "OUTCOMES", "STEP_WARN_S", "ProbeResult",
           "slow_warning"]  # fmt: skip

FIRST_CHUNK_TIMEOUT_S = 15.0  # the probe's first-chunk limit, named in the timeout warning
STEP_WARN_S = 3.5
DECISION_WARN_S = 0.4
OUTCOMES = frozenset({"ok", "timeout", "error"})
_TARGETS = {"planner": (STEP_WARN_S, "each step"), "decisions": (DECISION_WARN_S, "each decision check")}


@dataclass(frozen=True, slots=True)
class ProbeResult:
    outcome: str  # ok | timeout | error; an error's text is never kept
    ttft_ms: float | None  # None: no text arrived
    total_ms: float


def slow_warning(job: str, provider: str, model: str, result: ProbeResult) -> str | None:
    """The warning line when the job's model is over its target, else None. Names only, never a URL or key."""
    target, each = _TARGETS[job]
    who = f"{job} ({safe_text(provider, 40)} {safe_text(model, 100)})"
    if result.outcome == "timeout" and result.ttft_ms is None:
        return (f"hc: slow model: {who} didn't answer the latency check within {FIRST_CHUNK_TIMEOUT_S:g} s; "
                f"{each} will take at least that long.")  # fmt: skip
    if result.outcome == "error" or result.total_ms / 1000 <= target:
        return None
    total = result.total_ms / 1000
    took = ("gave no text and took" if result.ttft_ms is None
            else f"took {result.ttft_ms / 1000:.1f} s to the first token and")  # fmt: skip
    return (f"hc: slow model: {who} {took} {total:.1f} s in total on its last check; {each} will take at "
            f"least {total:.1f} s, over the {target:.1f} s target.")  # fmt: skip
