"""The step outcome model (F061, ADR 0047; docs/sprints/F061.md § 1 D1, Rev 2 § 11.1, 11.2, 11.5).

`classify` turns one act result into a `StepOutcome`:
- `kind`: verified / failed / unverifiable / refused (spec B-9). `verified` only from a client read-back:
  never for a posted key (the client has no read-back for keys) and never without an `act_us`;
- `cause`: the wire reason, or the brain's own (no_answer, stopped, no_readback, inconsistent, unbound,
  unknown_reason);
- `effect`: whether the app may have been changed. F067's retry policy reads it: only `none` may be retried
  without a fresh observe; `maybe`/`changed` never auto-retry (ADR 0047).
Fail closed: an unbound result, a lost answer, a stop, an unknown status or a reason that doesn't fit its
status is `unverifiable / maybe`. Pure; no I/O; no screen text in or out.

`failure_note` is the fixed planner note F067 will send after a failed step (integers and enum values only).
"""

from dataclasses import dataclass
from enum import StrEnum

from hc.core.action import Verb
from hc.safety.stopped import STOPPED

NO_ANSWER = "no_answer"  # act_send's local status: no act_result in time


class Kind(StrEnum):
    VERIFIED = "verified"
    FAILED = "failed"
    UNVERIFIABLE = "unverifiable"
    REFUSED = "refused"


class Effect(StrEnum):
    NONE = "none"  # the client guarantees nothing changed
    MAYBE = "maybe"  # the app may have changed
    CHANGED = "changed"  # read back: the intended state holds


class Cause(StrEnum):
    # wire reasons (protocol v1.6 refusal_reason and failure_reason)
    STALE = "stale"
    NOT_ARMED = "not_armed"
    STOPPED = "stopped"
    BAD_TICKET = "bad_ticket"
    SECURE_FIELD = "secure_field"
    UNREACHABLE = "unreachable"
    FOCUS_CHANGED = "focus_changed"
    WRONG_APP = "wrong_app"
    EXPIRED = "expired"
    REPLAYED = "replayed"
    BUSY = "busy"
    PRIVATE_MODE = "private_mode"
    REPLACED = "replaced"  # F185 v1.9: the task fence refused it before any effect
    NO_EFFECT = "no_effect"
    AX_ERROR = "ax_error"
    UNSUPPORTED = "unsupported"
    TIMEOUT = "timeout"
    MISMATCH = "mismatch"
    # the brain's own
    NO_ANSWER = "no_answer"
    NO_READBACK = "no_readback"
    INCONSISTENT = "inconsistent"
    UNBOUND = "unbound"
    UNKNOWN_REASON = "unknown_reason"


REFUSAL_REASONS = frozenset({
    "stale", "not_armed", "stopped", "bad_ticket", "secure_field", "unreachable", "focus_changed",
    "wrong_app",
    "expired", "replayed", "busy", "private_mode", "replaced",
})  # fmt: skip
FAILURE_REASONS = frozenset({"no_effect", "ax_error", "unsupported", "timeout", "mismatch", "stale"})
NO_CHANGE_FAILURES = frozenset({"stale", "unsupported"})  # ADR 0041: the client wrote nothing


@dataclass(frozen=True, slots=True)
class StepOutcome:
    kind: Kind
    cause: Cause | None
    effect: Effect

    def __post_init__(self) -> None:
        if type(self.kind) is not Kind or type(self.effect) is not Effect:
            raise TypeError("StepOutcome needs a Kind and an Effect")
        if self.cause is not None and type(self.cause) is not Cause:
            raise TypeError("StepOutcome.cause must be a Cause or None")


def _u(cause: Cause | None) -> StepOutcome:
    return StepOutcome(Kind.UNVERIFIABLE, cause, Effect.MAYBE)


def _pair_ok(status: str, reason: str | None) -> bool:
    if status in ("verified", "unverifiable"):
        return reason is None
    if status == "failed":
        return reason in FAILURE_REASONS
    if status == "refused":
        return reason in REFUSAL_REASONS
    return False


def classify(verb: Verb, status: object, reason: object, act_us: object, *, bound: bool) -> StepOutcome:
    """One sent act's outcome; first match wins (docs/sprints/F061.md D1 with Rev 2 § 11.1, 11.2)."""
    if bound is not True:
        return _u(Cause.UNBOUND)
    if status == NO_ANSWER:
        return _u(Cause.NO_ANSWER)
    if status == STOPPED:
        return _u(Cause.STOPPED)
    if not isinstance(status, str) or not (reason is None or isinstance(reason, str)):
        return _u(Cause.UNKNOWN_REASON)
    if not _pair_ok(status, reason):
        return _u(Cause.UNKNOWN_REASON)
    timed = type(act_us) is int
    if status == "verified":
        if not timed:
            return _u(Cause.INCONSISTENT)
        if verb is Verb.KEYS:
            return _u(Cause.NO_READBACK)
        return StepOutcome(Kind.VERIFIED, None, Effect.CHANGED)
    if status == "unverifiable":
        return _u(None)
    cause = Cause(str(reason))  # a known reason: _pair_ok checked it
    if status == "refused":
        acted = verb is Verb.KEYS or timed  # a key may be out before a stop (ActExecutor keys)
        return StepOutcome(Kind.REFUSED, cause, Effect.MAYBE if acted else Effect.NONE)
    no_change = not timed or reason in NO_CHANGE_FAILURES
    return StepOutcome(Kind.FAILED, cause, Effect.NONE if no_change else Effect.MAYBE)


EFFECT_PHRASES = {Effect.NONE: "did not change", Effect.MAYBE: "may have changed", Effect.CHANGED: "changed"}


def _count(value: object, low: int) -> int:
    if type(value) is not int or value < low:
        raise ValueError("the failure note takes non-negative integers (step >= 1)")
    return value


def failure_note(step: int, outcome: StepOutcome, *, done: int, consecutive: int) -> str:
    """The fixed note for the next planner turn after a step that wasn't verified (F067 wires it)."""
    if type(outcome) is not StepOutcome:
        raise TypeError("failure_note needs a StepOutcome")
    kind, cause, effect = outcome.kind, outcome.cause, outcome.effect
    if type(kind) is not Kind or type(effect) is not Effect:
        raise TypeError("failure_note takes only the outcome's own enums")
    if cause is not None and type(cause) is not Cause:
        raise TypeError("failure_note takes only the outcome's own enums")
    n, m, k = _count(step, 1), _count(done, 0), _count(consecutive, 0)
    why = "none" if cause is None else cause.value
    return (
        f"Your previous plan stopped at its step {n}: the step was {kind.value} ({why}); the app "
        f"{EFFECT_PHRASES[effect]}. {m} step(s) of this task are done so far; {k} failed in a row in this "
        "app. Look at the screen below before planning what is left."
    )
