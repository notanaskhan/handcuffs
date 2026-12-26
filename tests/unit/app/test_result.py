"""F180 result rule (hc.app.result; contract Rev 2 R1/R2): every row, first match wins, and totality over
every stage, exit code 0..255 and a grid of counts."""

import itertools
from typing import Any, get_args

import pytest

from hc.app.progress import Counts
from hc.app.result import Stage, classify
from hc.app.task_messages import OUTCOMES, REASONS


def c(**kw: int) -> Counts:
    return Counts(**kw)


@pytest.mark.parametrize(
    ("stage", "code", "counts", "stop", "expected"),
    [
        # 1. queued, never started
        ("queued", 0, c(), None, ("stopped", None)),
        ("queued", 0, c(), "signal", ("stopped", None)),
        # 2. stopped while running; a lost client is client_lost
        ("turn", 15, c(planned=2), "button", ("stopped", None)),
        ("turn", 0, c(planned=2), "gesture", ("stopped", None)),
        ("turn", 130, c(), None, ("stopped", None)),
        ("turn", 15, c(), None, ("stopped", None)),
        ("turn", 6, c(), "peer_lost", ("failed", "client_lost")),
        # 2a. the client left because Accessibility isn't granted (it exited 3): not_trusted, not client_lost
        ("turn", 3, c(), "peer_lost", ("failed", "not_trusted")),
        ("turn", 3, c(planned=1), "peer_lost", ("failed", "not_trusted")),
        ("turn", 3, c(), "button", ("stopped", None)),
        ("build", 0, c(), "signal", ("stopped", None)),
        # 3. pre-turn stages
        ("check", 2, c(), None, ("failed", "bad_task")),
        ("resolve", 2, c(), None, ("failed", "unknown_app")),
        ("route", 9, c(), None, ("failed", "no_planner")),
        ("build", 8, c(), None, ("failed", "self_target")),
        ("build", 10, c(), None, ("failed", "rules")),
        ("build", 12, c(), None, ("failed", "claimed")),
        ("build", 99, c(), None, ("failed", "internal")),
        # 4. turn exit codes, one row each
        ("turn", 2, c(), None, ("failed", "bad_task")),
        ("turn", 3, c(), None, ("failed", "not_trusted")),
        ("turn", 4, c(), None, ("failed", "unreachable")),
        ("turn", 5, c(), None, ("failed", "client_lost")),
        ("turn", 6, c(), None, ("failed", "client_lost")),
        ("turn", 7, c(), None, ("failed", "internal")),
        ("turn", 8, c(), None, ("failed", "self_target")),
        ("turn", 9, c(), None, ("failed", "no_planner")),
        ("turn", 10, c(), None, ("failed", "rules")),
        ("turn", 11, c(), None, ("failed", "gave_up")),
        ("turn", 12, c(), None, ("failed", "claimed")),
        ("turn", 14, c(), None, ("failed", "internal")),
        ("turn", 16, c(), None, ("failed", "vision")),
        ("turn", 1, c(planned=3), None, ("failed", "internal")),
        ("turn", 255, c(), None, ("failed", "internal")),
        # 5. code 0, from the counts. F153: a Rehearsal would-ask step is a planned step, never
        # `confirm_unavailable` (the bar shows its own would-ask progress line, R14 a)
        ("turn", 0, c(planned=1, internal=1), None, ("failed", "internal")),
        ("turn", 0, c(planned=2, confirm=1, fail=1), None, ("failed", "gave_up")),
        ("turn", 0, c(planned=1, confirm=1), None, ("done", None)),
        ("turn", 0, c(planned=2, confirm=1, denied=1), None, ("partial", None)),
        ("turn", 0, c(ask=1), None, ("cancelled", "needs_answer")),  # ask-only plan (M29)
        ("turn", 0, c(planned=1, ask=1), None, ("cancelled", "needs_answer")),  # ask + tap
        ("turn", 0, c(ask=1, fail=1), None, ("cancelled", "needs_answer")),
        ("turn", 0, c(fail=1), None, ("failed", "gave_up")),  # fail-only plan (M29)
        ("turn", 0, c(planned=2, fail=1), None, ("failed", "gave_up")),  # fail + tap
        ("turn", 0, c(planned=2), None, ("done", None)),
        ("turn", 0, c(planned=2, denied=1), None, ("partial", None)),
        ("turn", 0, c(denied=2), None, ("failed", "all_denied")),
        ("turn", 0, c(), None, ("failed", "nothing_planned")),  # done-only or say-only plan (M29)
        # 2026-12-26: no step, but a closing sentence ("It's already open."): the goal already held
        ("turn", 0, Counts(answer="It's already open."), None, ("done", None)),
        ("turn", 0, Counts(answer="x", denied=1), None, ("failed", "all_denied")),
        ("turn", 0, Counts(answer="x", fail=1), None, ("failed", "gave_up")),
    ],
)
def test_rows(stage: Stage, code: int, counts: Counts, stop: str | None, expected: tuple[Any, Any]) -> None:
    assert classify(stage, code, counts, stop) == expected


@pytest.mark.parametrize(
    ("card", "expected"),
    [("no", ("cancelled", "declined")), ("timeout", ("cancelled", "confirm_timeout")),
     ("cancelled", ("cancelled", "confirm_unavailable")), ("error", ("cancelled", "confirm_unavailable")),
     ("yes", ("failed", "gave_up")), (None, ("failed", "gave_up"))],
)  # fmt: skip
def test_a_card_ending_comes_before_the_exit_code(card: str | None, expected: tuple[Any, Any]) -> None:
    """F153: a declined card ends the turn with exit 11 (planner_failed's code), so the card row comes first
    (mutant M31); a stop still wins over the card (it is the stop row)."""
    assert classify("turn", 11, c(planned=1), None, card) == expected
    assert classify("turn", 15, c(planned=1), "gesture", card) == ("stopped", None)
    assert classify("queued", 0, c(), None, card) == ("stopped", None)


def test_done_needs_a_planned_input_step() -> None:  # M29
    for counts in (c(), c(ask=1), c(fail=1), c(denied=1)):
        assert classify("turn", 0, counts, None)[0] != "done"


def test_totality() -> None:
    grid = [c(**dict(zip(("planned", "denied", "confirm", "ask", "fail", "internal"), values, strict=True)))
            for values in itertools.product((0, 1), repeat=6)]  # fmt: skip
    stops = (None, "button", "gesture", "signal", "peer_lost")
    for stage, code, counts, stop in itertools.product(get_args(Stage), range(256), grid, stops):
        outcome, reason = classify(stage, code, counts, stop)
        assert outcome in OUTCOMES and (reason is None or reason in REASONS)
        if stop is not None or stage == "queued":
            assert outcome in ("stopped", "failed") and outcome != "done"


@pytest.mark.parametrize("stage", get_args(Stage))
@pytest.mark.parametrize("stop", [None, "button", "peer_lost", "replace_timeout"])
@pytest.mark.parametrize("code", [0, 3, 15, 130])
def test_replaced_beats_every_other_row(stage: Any, stop: str | None, code: int) -> None:  # F185 row 0, T-R1
    assert classify(stage, code, c(planned=2, denied=1), stop, replaced=True) == ("stopped", "replaced")


def test_not_replaced_is_unchanged() -> None:
    assert classify("turn", 0, c(planned=1), None, replaced=False) == classify("turn", 0, c(planned=1), None)
