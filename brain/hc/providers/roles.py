"""Model roles (docs/general-agent.md § 8, ADR 0086): code asks for a role, routing.toml maps it to a model.

| role     | used for                                         | default            |
|----------|--------------------------------------------------|--------------------|
| fast     | routine choices (the asked read of the user's words) | claude-haiku-5-5 |
| planner  | the computer-use loop (understanding, steps)     | [planner] cu_model, else claude-sonnet-5-6 |
| recovery | stuck: repeated failed / refused / no-change steps | claude-opus-5-6  |

Model IDs from platform.claude.com/docs/en/about-claude/models/overview (read 2026-12-25); all three are in
the computer-use toolset's supported list (computer_toolset_20260801, read the same day).

The optional table (absent: the defaults; today's `[planner] model / cu_model` files keep working):

    [roles]
    fast = "claude-haiku-5-5"
    planner = "claude-sonnet-5-6"   # wins over [planner] cu_model when both are set
    recovery = "claude-opus-5-6"
    escalate_after = 2              # consecutive failed batches before the recovery model takes over (1-5)

Escalation is on failure, never by default (hc.cu.escalate): at most once per task, back to planner on the
next task. Errors are fixed messages naming only `[roles]` and a known field.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal

from hc.providers.routing_file import RoutingError
from hc.telemetry.timing import check_model

Role = Literal["fast", "planner", "recovery"]
ROLES: Final = ("fast", "planner", "recovery")
FAST: Final = "claude-haiku-5-5"
PLANNER: Final = "claude-sonnet-5-6"
RECOVERY: Final = "claude-opus-5-6"
ESCALATE_AFTER: Final = 2
ESCALATE_RANGE: Final = (1, 5)
FIELDS: Final = frozenset({*ROLES, "escalate_after"})


@dataclass(frozen=True, slots=True)
class ModelRoles:
    fast: str = FAST
    planner: str = PLANNER
    recovery: str = RECOVERY
    escalate_after: int = ESCALATE_AFTER

    def model(self, role: Role) -> str:
        return {"fast": self.fast, "planner": self.planner, "recovery": self.recovery}[role]


def parse_roles(value: object, cu_model: str | None = None) -> ModelRoles:
    """`[roles]` (or None) plus the planner's `cu_model` -> ModelRoles; a bad table is RoutingError."""
    if value is None:
        return ModelRoles(planner=cu_model or PLANNER)
    if not isinstance(value, Mapping):
        raise RoutingError("[roles] must be a table")
    if set(value) - FIELDS:
        raise RoutingError("[roles] has an unknown setting (fast, planner, recovery, escalate_after)")
    models = {role: _model(role, value.get(role)) for role in ROLES}
    after = value.get("escalate_after", ESCALATE_AFTER)
    low, high = ESCALATE_RANGE
    if type(after) is not int or not low <= after <= high:
        raise RoutingError(f"[roles] escalate_after: must be a whole number from {low} to {high}")
    return ModelRoles(fast=models["fast"] or FAST, planner=models["planner"] or cu_model or PLANNER,
                      recovery=models["recovery"] or RECOVERY, escalate_after=after)  # fmt: skip


def _model(role: str, value: Any) -> str | None:
    if value is None:
        return None
    ok = type(value) is str
    if ok:
        try:
            check_model(value)
        except TypeError, ValueError:
            ok = False
    if not ok:
        raise RoutingError(f"[roles] {role}: must be a plain model name")
    return str(value)
