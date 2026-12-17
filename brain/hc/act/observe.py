"""Observe producer (F040): the only code that builds a wire `observe` request (guardrail:
tests/guardrails/observe_producer.py).

It asks `may_observe()` first. With reads off (or no labels) it returns Refused(label.reads) and builds
nothing, so nothing can be sent; labels that belong to another agent return Refused(label.unknown). In
Private mode (F042, `private_app` set) any app but exactly that one returns Refused(deny.private_mode), and
the request carries `private_app` so the client can refuse too. It
builds the message only; sending is the session's (F030), which must send nothing but what this returns.
"""

import secrets
from dataclasses import dataclass

from hc.core.refs import AgentRef, AppRef
from hc.safety.labels import LABEL_RULES, READS, UNKNOWN, Labels, may_observe
from hc.safety.private_mode import PRIVATE, may_observe_private
from hc.wire.codec import Observe
from hc.wire.common import AppTarget
from hc.wire.observe import ObserveBody

WIRE_MAJOR = 1  # ProtocolMajor accepts exactly 1


@dataclass(frozen=True, slots=True)
class Refused:
    rule_id: str

    def __post_init__(self) -> None:
        if self.rule_id not in LABEL_RULES | {PRIVATE}:
            raise ValueError("Refused.rule_id must be a label rule id or deny.private_mode")


def build_observe(
    agent: AgentRef,
    app: AppRef,
    labels: Labels | None,
    *,
    budget_ms: int,
    ts_ns: int,
    private_app: str | None = None,
    find: str | None = None,
    step: bool = False,
) -> Observe | Refused:
    """An Observe for `agent` on `app`, or Refused. Bad budgets or text raise ValueError (pydantic)."""
    if type(agent) is not AgentRef or type(app) is not AppRef:
        raise TypeError("build_observe needs an AgentRef and an AppRef")
    if type(labels) is Labels and labels.agent is not None and labels.agent.id != agent.id:
        return Refused(UNKNOWN)
    if not may_observe(labels, agent):
        return Refused(READS)
    if not may_observe_private(private_app, app.bundle_id):
        return Refused(PRIVATE)
    body = ObserveBody(app=AppTarget(bundle_id=app.bundle_id, pid=app.pid), budget_ms=budget_ms,
                       private_app=private_app, find=find, step=step)  # fmt: skip
    return Observe(v=WIRE_MAJOR, id=f"msg_{secrets.token_hex(12)}", agent=str(agent.id), ts_ns=ts_ns,
                   type="observe", body=body)  # fmt: skip


__all__ = ["Refused", "build_observe"]
