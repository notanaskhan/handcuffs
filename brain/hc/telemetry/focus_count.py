"""The bring-forward counter (F053 test step 4; spec § 7 "Steps needing bring-forward: reported per app").

One count per bring step in which the client activated the target: `return_us` is not null (with a hold, 0
means "activated, not yet restored", ADR 0037). Kept per (agent, app bundle id); ids and numbers only. The
`bring_forward` span with `focus_change: true` records the same events in the timing log, which the benchmark
harness (F099) reads.
"""

from collections import Counter

from hc.core.ids import AgentId


class FocusCount:
    def __init__(self) -> None:
        self._counts: Counter[tuple[str, str]] = Counter()

    def add(self, agent: AgentId, bundle_id: str, *, return_us: int | None) -> bool:
        """Count one bring step; True iff it was a focus change (an activation was made)."""
        if return_us is None:
            return False
        if type(return_us) is not int:
            raise TypeError("return_us must be an int or None")
        if return_us < 0:
            raise ValueError("return_us must be >= 0")
        self._counts[(str(agent), bundle_id)] += 1
        return True

    def get(self, agent: AgentId, bundle_id: str) -> int:
        return self._counts[(str(agent), bundle_id)]

    def per_app(self, agent: AgentId) -> dict[str, int]:
        return {app: n for (who, app), n in sorted(self._counts.items()) if who == str(agent)}

    def total(self) -> int:
        return sum(self._counts.values())
