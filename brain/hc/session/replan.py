"""Re-plans of one `hc run`: F050's stale re-plan and F067's failure re-plan (docs/sprints/F050.md § 1 G4,
ADR 0038; docs/sprints/F067.md § 1, § 2.1, ADR 0057).

F050: a step is stale when the client's `act_result` is `refused/stale` or the step check found the judged
target's fingerprint gone or twinned (`deny.stale_target`). `run_turn` then drops the rest of the turn and
plans again from a fresh observation, at most `MAX_STALE_REPLANS` times per run.

F067: a failed, unverifiable or expired/busy step (`Why.FAILED`), a card that ended without a Yes
(`Why.DECLINED`) or a step plan_stale refused (`Why.CHANGED`) drops the rest of the turn and plans again, at
most `MAX_STEP_RETRIES` times for one step: "one step" = `Progress.verified` hasn't grown since the last
failure. The third time the run pauses instead.

Every re-plan gets one fixed note: integers and the outcome's closed enum values only, never labels, refs,
values or anything the client or the model wrote.
- `n`: the 1-based index of the stopped action among the turn's submitted actions with an input verb
  (tap put keys scroll pick launch; say, ask, wait, look, find, done and fail don't count);
- `m`: acts with result `verified` so far in this run, across every planner turn.
"""

from dataclasses import dataclass
from enum import StrEnum

from hc.session.outcome import StepOutcome, failure_note
from hc.session.run_text import MAX_PLANNER_TURNS, MAX_STALE_REPLANS, MAX_STEP_RETRIES

__all__ = ["MAX_PLANNER_TURNS", "MAX_STALE_REPLANS", "MAX_STEP_RETRIES", "Progress", "Retry", "Stale", "Why",
           "declined_note", "note", "retry_note"]  # fmt: skip


@dataclass(frozen=True, slots=True)
class Stale:
    """A turn that ended on a stale step (n as above)."""

    step: int


class Why(StrEnum):
    FAILED = "failed"
    DECLINED = "declined"
    CHANGED = "changed"


@dataclass(frozen=True, slots=True)
class Retry:
    """F067: a turn that ended on a step to re-plan (n as above); `outcome` for `Why.FAILED` only."""

    step: int
    why: Why
    outcome: StepOutcome | None = None


@dataclass(slots=True)
class Progress:
    """Counts across one `hc run`: verified acts (m), stale re-plans, planner turns, and the failures of the
    current step (`failed_at`: the verified count when they happened)."""

    verified: int = 0
    replans: int = 0
    turns: int = 0
    failed_at: int = -1
    failures: int = 0

    def fail(self) -> int:
        """One more failure; returns how many in a row on this step (a verified step in between resets)."""
        if self.failed_at != self.verified:
            self.failed_at, self.failures = self.verified, 0
        self.failures += 1
        return self.failures


def _ints(step: object, done: object) -> None:
    if type(step) is not int or type(done) is not int or step < 1 or done < 0:
        raise ValueError("the re-plan note takes two non-negative integers")


def note(step: int, done: int) -> str:
    _ints(step, done)
    return (
        f"Your previous plan stopped before its step {step} because the screen changed. {done} step(s) "
        "of this task are done so far; the screen below shows the result. Plan only what is left."
    )


def declined_note(step: int, done: int) -> str:
    _ints(step, done)
    return (
        f"Your previous plan stopped at its step {step}: the user did not approve it, so nothing was done "
        f"for that step. {done} step(s) of this task are done so far. Plan what is left from the screen "
        "below; do not repeat the step the user did not approve."
    )


def retry_note(retry: Retry, *, done: int, consecutive: int) -> str:
    if retry.why is Why.DECLINED:
        return declined_note(retry.step, done)
    if retry.why is Why.CHANGED:
        return note(retry.step, done)
    if retry.outcome is None:
        raise ValueError("a failed step's note needs its outcome")
    return failure_note(retry.step, retry.outcome, done=done, consecutive=consecutive)
