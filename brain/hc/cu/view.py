"""The gate's view of one computer-use step (design note § 2-3, docs/policy.md "Vision path"): the client's
hit facts as the one target `e1` and the focus facts as `focused()`, plus the `CuStep` the input ticket is
built from, and `policy_facts()` naming the member for the policy table (ADR 0074). Immutable per step, so
nothing the gate reads can change while a stage awaits.

The facts are the client's AX hit-test; the AX context the model saw is never used here. A point or a focus
where AX found nothing readable has no element: the policy's `no_element` row (fail closed) decides it.
"""

from dataclasses import dataclass

from hc.safety.cu_body import CuStep
from hc.safety.intent import TargetInfo
from hc.wire.cu import HitFacts

REF = "e1"
UNKNOWN_ROLE = "AXUnknown"


def target_info(facts: HitFacts | None) -> TargetInfo | None:
    if facts is None:
        return None
    return TargetInfo(role=facts.role or UNKNOWN_ROLE, label=facts.label, value=facts.value, near=facts.near,
                      secure=facts.secure, context=None, subrole=facts.subrole,
                      in_web=facts.in_web)  # fmt: skip


@dataclass(frozen=True, slots=True)
class CuView:
    cu_step: CuStep
    target: TargetInfo | None = None  # the hit at the point (pointer members)
    focus: TargetInfo | None = None  # the focused element (type / key)

    def policy_facts(self) -> dict[str, object]:
        """The hit-test extras the policy stage reads (hc.safety.policy_facts): the member, for its kind."""
        return {"member": self.cu_step.member}

    def resolve(self, ref: str) -> TargetInfo | None:
        return self.target if ref == REF else None

    def focused(self) -> TargetInfo | None:
        return self.focus

    def table_gen(self) -> int:
        return 0

    def fingerprint(self, ref: str) -> str | None:
        return self.cu_step.fingerprint if ref == REF else None

    def focused_fingerprint(self) -> str | None:
        return self.cu_step.fingerprint if self.focus is not None else None
