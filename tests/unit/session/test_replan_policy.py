"""F067 (docs/sprints/F067.md § 1, § 2.1, § 2.2, Rev 2 R3): the retry counter, the fixed notes and the one
closed
table that sorts a step's result into goes on / stale / unreachable / re-plan / terminal. Pure; offline."""

import pytest

from hc.core.action import Verb
from hc.session import run_text as text
from hc.session.outcome import Cause, Effect, Kind, StepOutcome, failure_note
from hc.session.replan import (
    MAX_STEP_RETRIES,
    Progress,
    Retry,
    Why,
    declined_note,
    note,
    retry_note,
)
from hc.session.step_end import RETRY_REFUSALS, Next, verdict_for
from hc.session.task_loop import MAX_STEPS

FAILED = StepOutcome(Kind.FAILED, Cause.NO_EFFECT, Effect.NONE)


def test_the_caps() -> None:
    assert MAX_STEP_RETRIES == 2 and MAX_STEPS == 30  # F068's step cap replaced the 10-turn cap
    assert frozenset({"expired", "busy"}) == RETRY_REFUSALS


def test_progress_counts_failures_on_the_same_step_and_resets_on_progress() -> None:
    p = Progress()
    assert [p.fail(), p.fail(), p.fail()] == [1, 2, 3]
    p.work += 1
    assert p.fail() == 1  # a verified step of work in between: a new step
    assert p.fail() == 2
    p.verified += 2  # F193 Rev 1 M6: a verified launch (not work) never resets the count
    assert p.fail() == 3
    p.work += 2
    assert p.fail() == 1


def test_declined_note_is_fixed_text_with_integers() -> None:
    assert declined_note(2, 1) == (
        "Your previous plan stopped at its step 2: the user did not approve it, so nothing was done for that "
        "step. 1 step(s) of this task are done so far. Plan what is left from the screen below; do not "
        "repeat "
        "the step the user did not approve."
    )


@pytest.mark.parametrize("bad", [(0, 0), (1, -1), ("1", 0), (1, True), (1.0, 0)])
def test_declined_note_takes_integers_only(bad: tuple[object, object]) -> None:
    with pytest.raises(ValueError):
        declined_note(*bad)  # type: ignore[arg-type]


def test_retry_note_picks_the_template() -> None:
    assert retry_note(Retry(2, Why.FAILED, FAILED), done=1, consecutive=3) == failure_note(
        2, FAILED, done=1, consecutive=3
    )
    assert retry_note(Retry(3, Why.DECLINED), done=0, consecutive=0) == declined_note(3, 0)
    assert retry_note(Retry(2, Why.CHANGED), done=1, consecutive=0) == note(2, 1)
    with pytest.raises(ValueError):
        retry_note(Retry(2, Why.FAILED), done=1, consecutive=0)  # a failed retry carries its outcome


def test_retry_lines() -> None:
    assert text.retrying("failed", 2, 1) == "step 2 didn't work; looking again (1 of 2)."
    assert text.retrying("declined", 3, 2) == "step 3 was not approved; planning the rest again (2 of 2)."
    assert (
        text.retrying("changed", 2, 1)
        == "the screen changed before step 2; planning the rest again (1 of 2)."
    )
    assert text.paused(2, 3) == "step 2 still didn't work after 3 tries; paused. Tell me how to go on."
    assert not hasattr(text, "TURN_CAP")  # F068: the step cap ends the run instead (task_end)
    assert text.paused_record("agt_cli", 2, 3, "failed") == (
        '{"agent":"agt_cli","event":"paused","step":2,"tries":3,"why":"failed"}'
    )
    assert text.declined("[a · B]", "declined", replan=True) == (
        "[a · B] declined: you said no; nothing was done and the rest of this turn was dropped."
    )
    assert text.declined("[a · B]", "other").endswith("the rest of this task was dropped.")


# --- the § 1 table (Rev 2 R3) -------------------------------------------------------------------------------

GO, STALE, UNREACH, RETRY, END = Next.GO, Next.STALE, Next.UNREACHABLE, Next.RETRY, Next.TERMINAL
ROWS = [
    # gate outcomes: nothing was sent (status None) -> the turn goes on
    (Verb.TAP, None, None, None, True, GO),
    (Verb.TAP, "verified", None, 1200, True, GO),
    (Verb.KEYS, "verified", None, 900, True, GO),  # a posted key (no read-back) goes on
    (Verb.LAUNCH, "verified", None, 0, True, GO),  # already running: act_us 0 is set
    (Verb.TAP, "verified", None, None, True, END),  # inconsistent: no act_us
    (Verb.TAP, "verified", None, 1200, False, END),  # unbound
    (Verb.TAP, "refused", "stale", None, True, STALE),
    *[
        (Verb.TAP, "refused", r, None, True, STALE) for r in ("unreachable", "focus_changed", "wrong_app")
    ],  # web-act
    (Verb.TAP, "failed", "no_effect", 1200, True, RETRY),
    (Verb.TAP, "failed", "ax_error", 1200, True, RETRY),
    (Verb.PUT, "failed", "mismatch", 1200, True, RETRY),
    (Verb.PUT, "failed", "stale", None, True, RETRY),
    (Verb.TAP, "failed", "unsupported", None, True, RETRY),
    (Verb.TAP, "failed", "timeout", 1200, True, RETRY),
    (Verb.TAP, "unverifiable", None, 1200, True, RETRY),
    (Verb.TAP, "refused", "expired", None, True, RETRY),
    (Verb.TAP, "refused", "busy", None, True, RETRY),
    *[
        (Verb.TAP, "refused", r, None, True, END)
        for r in (
            "not_armed",
            "bad_ticket",
            "secure_field",
            "replayed",
            "private_mode",
            "replaced",
            "stopped",
        )
    ],
    (Verb.TAP, "no_answer", None, None, True, END),
    (Verb.TAP, "stopped", None, None, True, END),
    (Verb.TAP, "weird", None, 1200, True, END),  # the default row
    (Verb.TAP, "refused", "no_effect", None, True, END),  # a reason that doesn't fit its status
    (Verb.TAP, "failed", "busy", 1200, True, END),
    (Verb.TAP, "verified", "stale", 1200, True, END),
    (Verb.TAP, "unverifiable", "busy", 1200, True, END),
    (Verb.TAP, "failed", "made_up", 1200, True, END),
]


@pytest.mark.parametrize(("verb", "status", "reason", "act_us", "bound", "want"), ROWS)
def test_the_policy_table(verb: Verb, status: object, reason: object, act_us: object, bound: bool,
                          want: Next) -> None:  # fmt: skip
    assert verdict_for(verb, status, reason, act_us, bound=bound) is want
