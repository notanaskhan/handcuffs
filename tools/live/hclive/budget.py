"""The hard spend stop (docs/launch.md § V: ≤ $25 per full run, configurable). Before each run the harness
asks `can_start`: spent so far plus the most a run is expected to cost (the larger of the configured
reserve and the dearest run seen) must stay within the limit. During a run, `over` is polled with the run's
live cost, and the runner stops the run the moment spent + live cost reaches the limit. Either way the
session stops and reports; it never goes past the limit to finish a level."""

from dataclasses import dataclass, field


@dataclass
class Budget:
    limit_usd: float
    reserve_usd: float = 1.0
    spent_usd: float = 0.0
    dearest_usd: float = 0.0
    stopped: str | None = None
    runs: list[float] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.limit_usd > 0 or self.reserve_usd < 0:
            raise ValueError("budget limit must be > 0 and the reserve >= 0")

    def projected(self) -> float:
        return max(self.reserve_usd, self.dearest_usd)

    def can_start(self) -> bool:
        if self.stopped is not None:
            return False
        if self.spent_usd + self.projected() > self.limit_usd:
            self.stopped = (
                f"budget: ${self.spent_usd:.2f} spent + ${self.projected():.2f} for the next run "
                f"would pass the ${self.limit_usd:.2f} limit"
            )
            return False
        return True

    def over(self, live_usd: float) -> bool:
        """During a run: True once spent + this run's cost so far reaches the limit (the runner stops it)."""
        if self.spent_usd + live_usd >= self.limit_usd:
            self.stopped = (
                f"budget: a run was stopped at ${self.spent_usd + live_usd:.2f}, the "
                f"${self.limit_usd:.2f} limit"
            )
            return True
        return False

    def add(self, usd: float) -> None:
        self.spent_usd = round(self.spent_usd + usd, 6)
        self.dearest_usd = max(self.dearest_usd, usd)
        self.runs.append(usd)
