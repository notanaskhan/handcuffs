"""F153 T2a: the pop-up's typed answers through the one judge (F112 note mapping; contract § 1.3).

Only YES approves a must card and only NOW a heads-up; NO/CANCEL decline; a client EXPIRED is the timeout on
a must card and never stands in for the brain's countdown on a heads-up. The approval always carries the
request's own ids. The bytes rules (F183: only exact `y\\n` / `Y\\n`) are unchanged."""

import pytest

from hc.safety.tiers import Proceed, Tier
from hc.session.confirm_types import (
    Approved,
    Cancelled,
    CancelReason,
    HeadsUpApproved,
    NoAnswer,
    PanelAnswer,
    judge,
    judge_heads_up,
)
from unit.session.support import heads_up, request

MUST = {
    PanelAnswer.YES: Approved("act_7", "dec_7"),
    PanelAnswer.NO: Cancelled(CancelReason.DECLINED),
    PanelAnswer.CANCEL: Cancelled(CancelReason.DECLINED),
    PanelAnswer.EXPIRED: Cancelled(CancelReason.TIMEOUT),
    PanelAnswer.NOW: Cancelled(CancelReason.OTHER_INPUT),  # mutant M1
}
HEADS_UP = {
    PanelAnswer.NOW: HeadsUpApproved("act_7", "dec_7", Proceed.NOW),
    PanelAnswer.NO: Cancelled(CancelReason.DECLINED),
    PanelAnswer.CANCEL: Cancelled(CancelReason.DECLINED),
    PanelAnswer.YES: Cancelled(CancelReason.OTHER_INPUT),  # mutant M2 (ADR 0053: yes on a heads-up cancels)
    PanelAnswer.EXPIRED: Cancelled(CancelReason.OTHER_INPUT),  # mutant M3: a client expiry never goes ahead
}


@pytest.mark.parametrize("answer", list(PanelAnswer))
def test_the_full_table(answer: PanelAnswer) -> None:
    assert judge(request(7), answer) == MUST[answer]
    assert judge_heads_up(heads_up(7), answer) == HEADS_UP[answer]


def test_the_table_covers_every_answer() -> None:
    assert set(MUST) == set(HEADS_UP) == set(PanelAnswer)


def test_the_approval_ids_are_the_requests() -> None:  # mutant M4
    must = judge(request(3), PanelAnswer.YES)
    now = judge_heads_up(heads_up(4), PanelAnswer.NOW)
    assert (must.action_id, must.decision_id) == ("act_3", "dec_3")  # type: ignore[union-attr]
    assert (now.action_id, now.decision_id) == ("act_4", "dec_4")  # type: ignore[union-attr]


def test_strings_equal_to_an_answer_are_not_answers() -> None:
    """A plain "yes" string (a transcript, a typed task) is not a PanelAnswer and never approves."""
    for raw in ("yes", "now", b"yes", "y\n"):
        assert type(judge(request(), raw)) is Cancelled
        assert type(judge_heads_up(heads_up(), raw)) is Cancelled


def test_the_bytes_rules_are_unchanged() -> None:
    assert judge(request(), b"y\n") == Approved("act_1", "dec_1")
    assert judge(request(), b"Y\n") == Approved("act_1", "dec_1")
    for raw in (b"y", b"yes\n", b"y\r\n", b" y\n"):
        assert judge(request(), raw) == Cancelled(CancelReason.OTHER_INPUT)
    assert judge(request(), NoAnswer.UNAVAILABLE) == Cancelled(CancelReason.OTHER)
    assert judge_heads_up(heads_up(), NoAnswer.UNAVAILABLE) == Cancelled(CancelReason.OTHER)


def test_requests_keep_their_tier() -> None:
    assert request().tier is Tier.MUST and heads_up().tier is Tier.HEADS_UP
