"""Model roles in the vision loop (ADR 0086, docs/general-agent.md § 8): escalate on failure, not by default.

A task starts on the planner role's provider. After `escalate_after` consecutive batches that failed (a step
errored, was refused or denied by the gate, or the last step changed nothing on screen), the recovery role's
provider (`provider.recovery`, same connection) takes over for the rest of the task: at most one escalation
per task, and the next task starts on the planner again (one `Escalation` per `CuTask`). A pause because the
user is using the Mac is not a failure.

The recovery model starts a fresh history (a fresh screenshot and the task again, with RECOVERY_NOTE): a
history written by another model carries that model's thinking blocks, which aren't meant to be replayed to a
different one. Spend is kept per role so the cost line and `cu_end` report each.
"""

from collections.abc import Iterable
from typing import Any, Final

from hc.cu.cost import Spend
from hc.providers.computer_use import CuResult

RECOVERY_NOTE: Final = (
    "An earlier attempt at this task got stuck: its last steps failed, were refused or changed nothing. "
    "Look at the screen afresh and try a different way. Don't repeat a step that was refused."
)
AFTER_RANGE: Final = (1, 5)
DEFAULT_AFTER: Final = 2


class Escalation:
    def __init__(self, provider: Any) -> None:
        self.planner = provider
        recovery = getattr(provider, "recovery", None)
        self.recovery = recovery if recovery is not None and recovery is not provider else None
        after = getattr(provider, "escalate_after", DEFAULT_AFTER)
        low, high = AFTER_RANGE
        self.after = after if type(after) is int and low <= after <= high else DEFAULT_AFTER
        self.streak = 0
        self.escalated = False
        self.spends = {"planner": Spend(_model(provider))}

    @property
    def role(self) -> str:
        return "recovery" if self.escalated else "planner"

    @property
    def provider(self) -> Any:
        return self.recovery if self.escalated else self.planner

    def spend(self) -> Spend:
        """The current role's spend."""
        return self.spends.setdefault(self.role, Spend(_model(self.provider)))

    def vision(self) -> Spend:
        """R3 (§ 10.7): the reflex's vision point calls (the planner's connection and model), its own line."""
        return self.spends.setdefault("vision", Spend(_model(self.planner)))

    def after_batch(self, results: Iterable[CuResult], *, unchanged: bool) -> bool:
        """Count the batch; True exactly once, when the task should switch to the recovery role now."""
        failed = unchanged or any(r.is_error for r in results)
        self.streak = self.streak + 1 if failed else 0
        if not failed or self.escalated or self.recovery is None or self.streak < self.after:
            return False
        self.escalated, self.streak = True, 0
        return True

    def counts(self) -> dict[str, int]:
        """`cu_end` totals across roles (integers only), plus the recovery role's own share."""
        spends = list(self.spends.values())
        rec = self.spends.get("recovery")
        vis = self.spends.get("vision")

        def total(field: str) -> int:
            return sum(int(getattr(spend, field)) for spend in spends)

        return {"turns": total("turns"), "model_ms": total("model_ms"), "in_tokens": total("input_tokens"),
                "cached_tokens": total("cache_read"), "cache_write_tokens": total("cache_write"),
                "out_tokens": total("output_tokens"), "cost_micro_usd": sum(s.micro_usd() for s in spends),
                "escalated": int(self.escalated), "recovery_turns": rec.turns if rec is not None else 0,
                "recovery_cost_micro_usd": rec.micro_usd() if rec is not None else 0,
                "vision_calls": vis.turns if vis is not None else 0,
                "vision_cost_micro_usd": vis.micro_usd() if vis is not None else 0}  # fmt: skip

    def lines(self) -> list[str]:
        """One cost line per role that made a model call, naming the role."""
        return [f"{role}: {spend.line()}" for role, spend in self.spends.items() if spend.turns]


def _model(provider: Any) -> str:
    model = getattr(provider, "model", "")
    return model if isinstance(model, str) else ""
