"""Re-plans of one `hc run`: F050's stale re-plan and F067's failure re-plan (docs/sprints/F050.md § 1 G4,
ADR 0038; docs/sprints/F067.md § 1, § 2.1, ADR 0060).

F050: a step is stale when the client's `act_result` is `refused/stale` or the step check found the judged
target's fingerprint gone or twinned (`deny.stale_target`). `run_turn` then drops the rest of the turn and
plans again from a fresh observation, at most `MAX_STALE_REPLANS` times per run.

F067: a failed, unverifiable or expired/busy step (`Why.FAILED`), a card that ended without a Yes
(`Why.DECLINED`) or a step plan_stale refused (`Why.CHANGED`) drops the rest of the turn and plans again, at
most `MAX_STEP_RETRIES` times for one step: "one step" = `Progress.verified` hasn't grown since the last
failure. The third time the run pauses instead.

F067 security review (MEDIUM): a decline is never forgotten within a run. A card of a one-tap consequential
class (send, spend, delete, quit, grant, any name-floor id) that ends with No, Cancel or other input, and any
card that times out, pauses the run at once (`Retry.final`): no re-plan, so an injected "press Escape, then
Send again" loop never gets a second card. Any other declined card re-plans, but `Progress.declines` is a
sticky per-run count that verified progress never resets: the third decline in a run pauses.

Every re-plan gets one fixed note: integers and the outcome's closed enum values only, never labels, refs,
values or anything the client or the model wrote.
- `n`: the 1-based index of the stopped action among the turn's submitted actions with an input verb
  (tap put keys scroll pick launch; say, ask, wait, look, find, done and fail don't count);
- `m`: acts with result `verified` so far in this run, across every planner turn.
F068 bounds the run by its step cap (hc.session.task_loop), which replaced F067's interim planner-turn cap.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from hc.session.outcome import StepOutcome, failure_note
from hc.session.progress_watch import Trail
from hc.session.run_text import MAX_STALE_REPLANS, MAX_STEP_RETRIES

__all__ = ["MAX_STALE_REPLANS", "MAX_STEP_RETRIES", "Progress", "Retry", "Stale", "Why",
           "declined_note", "note", "retry_note"]  # fmt: skip


@dataclass(frozen=True, slots=True)
class Stale:
    """A turn that ended on a stale step (n as above). web-act: `transient` is "client" for a client refusal
    that the front app or focus moved under the step (focus_changed, wrong_app, unreachable) and "wait" for a
    focus that moved, or a re-check that failed, while the planner's `wait` ran; "" otherwise. Those could be
    the user taking over, so they re-plan only on the conditions of run_loop._transient_ok."""

    step: int
    transient: str = ""


class Why(StrEnum):
    FAILED = "failed"
    DECLINED = "declined"
    CHANGED = "changed"
    NOT_OPENED = "not_opened"  # F193 D5: a launch that didn't open (re-plannable rows only)
    SWITCHING = "switching"  # F193 D4a: the bounce pause (never a Retry; the paused line's why)


@dataclass(frozen=True, slots=True)
class Retry:
    """F067: a turn that ended on a step to re-plan (n as above); `outcome` for `Why.FAILED` only.
    `final` (security review MEDIUM, LOW): a declined one-tap card or a timed-out card pauses the run."""

    step: int
    why: Why
    outcome: StepOutcome | None = None
    final: bool = False
    missed: str | None = None  # F193 D5: `Why.NOT_OPENED`'s fixed note (retarget_text.did_not_open)
    launched: str | None = None  # chrome-task: NOT_OPENED's bundle id (never planned again this task)
    app_name: str | None = None  # chrome-task: its catalog name, for the could-not line
    hint: str | None = None  # pointer-click: tap_fallback.UNCLICKABLE_NOTE, its own note


@dataclass(slots=True)
class Progress:
    """Counts across one `hc run`: verified acts (m), stale re-plans, planner turns, and the failures of the
    current step (`failed_at`: the work count when they happened), and the run's declined cards
    (`declines`: sticky, never reset). F193: `work` (verified, or in Rehearsal planned, non-launch input
    acts), `moves` (task moves; never a Same), `visits` (D4a's window: the bundle ids reached since `work`
    last grew, seeded with the app it started in) and `moving` (the move whose first observation is due)."""

    verified: int = 0
    replans: int = 0
    turns: int = 0
    failed_at: int = -1
    failures: int = 0
    declines: int = 0
    work: int = 0
    moves: int = 0
    visits: list[str] = field(default_factory=list)
    moving: object | None = None
    steps: int = 0  # F068: input steps this task (each launch too) plus one per planner turn with none
    stale_at: int = 0  # web-act: `verified` when the stale re-plans were last counted from zero
    transients: int = 0  # web-act: transient re-plans this task (never re-armed by progress: MAX_TRANSIENTS)
    trail: Trail = field(default_factory=Trail)  # web-act: the steps run so far, and the no-progress count
    diag: Any = None  # web-act: the run's step diagnostics log (hc.telemetry.steps_log), or None
    run: str = ""  # web-act: the run id in that log
    ended: str | None = None  # web-act: how the task ended (the log's end value), once it has
    names: dict[str, str] = field(default_factory=dict)  # F068: casefolded bundle id -> the observed name
    # chrome-task: casefolded bundle ids of launches that didn't open -> the name for the could-not line
    failed_launches: dict[str, str] = field(default_factory=dict)

    def fail(self) -> int:
        """One more failure; returns how many in a row on this step (Rev 1 M6: keyed on `work`, so a verified
        launch in between never resets it)."""
        if self.failed_at != self.work:
            self.failed_at, self.failures = self.work, 0
        self.failures += 1
        return self.failures

    def stale(self) -> int:
        """web-act: one more stale re-plan; the count starts again once a step was verified since the last
        one (a web task re-plans after most page changes). Returns the count for this stretch."""
        if self.verified != self.stale_at:
            self.stale_at, self.replans = self.verified, 0
        self.replans += 1
        return self.replans

    def worked(self, bundle_id: str) -> None:
        """D4a: one more step of work in `bundle_id`; the bounce window starts again there."""
        self.work += 1
        self.visits = [bundle_id.casefold()]

    def pauses(self, retry: Retry, tries: int) -> bool:
        """Whether this re-plan cause pauses the run instead: a final decline, the run's third decline, or
        the step's third try. Counts the decline (call once per Retry)."""
        if retry.why is Why.DECLINED:
            self.declines += 1
            if retry.final or self.declines > MAX_STEP_RETRIES:
                return True
        # web-act: a plan the screen outdated (`changed`) never pauses: the run looks again and re-plans, and
        # the no-progress check (progress_watch) or the step cap bounds it
        return tries > MAX_STEP_RETRIES and retry.why is not Why.CHANGED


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
    if retry.why is Why.NOT_OPENED:
        if retry.missed is None:
            raise ValueError("a launch that didn't open needs its note")
        return retry.missed
    if retry.outcome is None:
        raise ValueError("a failed step's note needs its outcome")
    return failure_note(retry.step, retry.outcome, done=done, consecutive=consecutive)
