"""F062 T47 (docs/sprints/F062.md Rev 2 R18, Rev 3 S1/S3): the journal's status follows F061's effect.

Over F061's whole `put` matrix (every wire status x every reason in its closed enum x act_us null or set,
plus the brain's own no_answer and stopped), driven through `ActSender.deliver`'s settle helper:
- pass 1, every verified row carrying a valid, length-matching insert range (so only the effect decides):
  not_applied iff effect is none; applied iff effect is changed; uncertain otherwise;
- pass 2, the same matrix with no range: nothing is ever applied.
The matrix is built from the wire enums and F061's own sets, never from a hand-written list.
"""

from typing import get_args

import pytest
from hc.act.journal import APPLIED, NOT_APPLIED, UNCERTAIN, UndoJournal
from hc.session.act_journal import settle_result

from hc.core.action import Verb
from hc.safety.stopped import STOPPED
from hc.session.outcome import FAILURE_REASONS, NO_ANSWER, REFUSAL_REASONS, Effect, classify
from hc.wire.act import ActResultBody
from unit.act.journal_support import make_act, utf16_len

TEXT = "más 😀"
STATUSES = get_args(ActResultBody.model_fields["status"].annotation)


def matrix() -> list[tuple[str, str | None, int | None]]:
    rows: list[tuple[str, str | None, int | None]] = []
    for status in (*STATUSES, NO_ANSWER, STOPPED):
        reasons: tuple[str | None, ...] = (None,)
        if status == "failed":
            reasons = tuple(sorted(FAILURE_REASONS))
        elif status == "refused":
            reasons = tuple(sorted(REFUSAL_REASONS))
        for reason in reasons:
            for act_us in (None, 900):
                rows.append((status, reason, act_us))
    return rows


def test_the_matrix_covers_the_wire() -> None:
    assert set(STATUSES) == {"verified", "failed", "unverifiable", "refused"}
    assert len(matrix()) == 2 * (2 + 1 + len(FAILURE_REASONS) + len(REFUSAL_REASONS) + 2)


def settle(status: str, reason: str | None, act_us: int | None, rng: tuple[int, int] | None) -> str:
    journal = UndoJournal()
    journal.record(make_act(text=TEXT, agent="agt_a", action_id="act_1"), 1)
    settle_result(journal, "agt_a", "act_1", status, reason, act_us, rng)
    [entry] = journal.entries("agt_a")
    return entry.status


@pytest.mark.parametrize(("status", "reason", "act_us"), matrix())
def test_pass_1_with_a_valid_range_only_the_effect_decides(status: str, reason: str | None,
                                                           act_us: int | None) -> None:  # fmt: skip
    rng = (11, utf16_len(TEXT)) if status == "verified" else None
    got = settle(status, reason, act_us, rng)
    effect = classify(Verb.PUT, status, reason, act_us, bound=True).effect
    assert (got == NOT_APPLIED) is (effect is Effect.NONE)
    assert (got == APPLIED) is (effect is Effect.CHANGED)
    if effect is Effect.MAYBE:
        assert got == UNCERTAIN


@pytest.mark.parametrize(("status", "reason", "act_us"), matrix())
def test_pass_2_without_a_range_nothing_is_applied(status: str, reason: str | None,
                                                   act_us: int | None) -> None:  # fmt: skip
    got = settle(status, reason, act_us, None)
    effect = classify(Verb.PUT, status, reason, act_us, bound=True).effect
    assert got != APPLIED
    assert (got == NOT_APPLIED) is (effect is Effect.NONE)
    if status == "verified":
        assert got == UNCERTAIN
