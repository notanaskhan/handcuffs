"""The gate's view of one computer-use step (design note § 2-3): the client's hit facts as the one target `e1`
   and the focus facts as `focused()`, plus the `CuStep` the input ticket is built from. Immutable per step,
   so nothing the gate reads can change while a stage awaits.

The facts are the client's AX hit-test; the AX context the model saw is never used here. A point where AX
found nothing readable is an unnamed, non-secure element for a click (the classifier treats it as unlabelled:
it just runs with a note, never as a known control); typing or keys with no readable focus have no focus,
which hard-deny refuses as `secure-unknown` (it might be a password field).
"""

from dataclasses import dataclass

from hc.safety.cu_body import CuStep
from hc.safety.intent import TargetInfo
from hc.wire.cu import HitFacts

REF = "e1"
UNKNOWN_ROLE = "AXUnknown"


def target_info(facts: HitFacts | None) -> TargetInfo:
    if facts is None:
        return TargetInfo(role=UNKNOWN_ROLE, label=None, secure=False, context=None)
    return TargetInfo(role=facts.role or UNKNOWN_ROLE, label=facts.label, secure=facts.secure, context=None,
                      subrole=facts.subrole, in_web=facts.in_web)  # fmt: skip


@dataclass(frozen=True, slots=True)
class CuView:
    cu_step: CuStep
    target: TargetInfo | None = None  # the hit at the point (pointer members)
    focus: TargetInfo | None = None  # the focused element (type / key)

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
