"""Observe producer (F040): the only code that builds a wire `observe` request (guardrail:
tests/guardrails/observe_producer.py).

It asks `may_observe()` first. With reads off (or no labels) it returns Refused(label.reads) and builds
nothing, so nothing can be sent; labels that belong to another agent return Refused(label.unknown). It
builds the message only; sending is the session's (F030), which must send nothing but what this returns.
"""

import secrets
from dataclasses import dataclass

from hc.core.refs import AgentRef, AppRef
from hc.safety.labels import LABEL_RULES, READS, UNKNOWN, Labels, may_observe
from hc.wire.codec import Observe
from hc.wire.common import AppTarget
from hc.wire.observe import ObserveBody

WIRE_MAJOR = 1  # ProtocolMajor accepts exactly 1


@dataclass(frozen=True, slots=True)
class Refused:
    rule_id: str

    def __post_init__(self) -> None:
        if self.rule_id not in LABEL_RULES:
            raise ValueError("Refused.rule_id must be a label rule id")


def build_observe(
    agent: AgentRef,
    app: AppRef,
    labels: Labels | None,
    *,
    budget_ms: int,
    ts_ns: int,
    private_app: str | None = None,
    find: str | None = None,
) -> Observe | Refused:
    """An Observe for `agent` on `app`, or Refused. Bad budgets or text raise ValueError (pydantic)."""
    if type(agent) is not AgentRef or type(app) is not AppRef:
        raise TypeError("build_observe needs an AgentRef and an AppRef")
    if type(labels) is Labels and labels.agent is not None and labels.agent.id != agent.id:
        return Refused(UNKNOWN)
    if not may_observe(labels, agent):
        return Refused(READS)
    body = ObserveBody(app=AppTarget(bundle_id=app.bundle_id, pid=app.pid), budget_ms=budget_ms,
                       private_app=private_app, find=find)  # fmt: skip
    return Observe(v=WIRE_MAJOR, id=f"msg_{secrets.token_hex(12)}", agent=str(agent.id), ts_ns=ts_ns,
                   type="observe", body=body)  # fmt: skip


__all__ = ["Refused", "build_observe"]
