"""F092: the offline heuristics, sure branches and the unsure band (decide/heuristics.py)."""

import pytest

from hc.decide.answers import AddressedAnswer, StaleAnswer, StepAnswer
from hc.decide.from_action import ScreenChange, Verify
from hc.decide.heuristics import addressed_guess, stale_guess, step_guess
from unit.decide.check_support import addressed_q, stale_q, step_q

YES, NO = AddressedAnswer.YES, AddressedAnswer.NO


@pytest.mark.parametrize(("utterance", "ptt", "want"), [
    ("Nova, open Safari", False, YES),
    ("nova open safari", False, YES),
    ("NOVA: scroll", False, YES),
    ("N\u043eva, open it", False, YES),  # Cyrillic o folds to o
    ("\uff2eova open it", False, YES),  # fullwidth N
    ("Orion, open Safari", False, NO),
    ("open Safari", False, None),
    ("Novak, open Safari", False, None),  # a word that only starts with the name
    ("please Nova open it", False, None),  # not at the start
    ("open Safari", True, YES),  # push-to-talk held
    ("Orion, open Safari", True, YES),  # PTT is the user's explicit choice of this agent
    ("", False, None),
])  # fmt: skip
def test_addressed(utterance: str, ptt: bool, want: AddressedAnswer | None) -> None:
    assert addressed_guess(addressed_q(utterance, ptt=ptt)) is want


def test_a_multi_word_name_and_a_shared_name() -> None:
    assert addressed_guess(addressed_q("Big Nova go", others=("Big",))) is NO
    assert addressed_guess(addressed_q("Nova go", others=("Nova",))) is YES  # same name ignored as "other"


@pytest.mark.parametrize(("verify", "after", "want"), [
    (Verify.VERIFIED, "x", StepAnswer.DONE),
    (Verify.FAILED, "hello", StepAnswer.NOT_DONE),
    (Verify.REFUSED, "hello", StepAnswer.NOT_DONE),
    (Verify.UNVERIFIABLE, "hello", StepAnswer.DONE),  # the put's text read back exactly
    (Verify.UNVERIFIABLE, "hello!", None),
    (Verify.UNVERIFIABLE, None, None),
])  # fmt: skip
def test_step_done(verify: Verify, after: str | None, want: StepAnswer | None) -> None:
    assert step_guess(step_q(verify, after=after)) is want


def test_a_secure_put_is_never_done_from_its_value() -> None:
    assert step_guess(step_q(Verify.UNVERIFIABLE, after="hello", secure=True)) is None


@pytest.mark.parametrize(("change", "want"), [
    (ScreenChange(refs_missing=1, same_gen=True), StaleAnswer.STALE),
    (ScreenChange(refs_moved=1), StaleAnswer.STALE),
    (ScreenChange(title_changed=True, same_gen=True), StaleAnswer.STALE),
    (ScreenChange(same_gen=True), StaleAnswer.FRESH),
    (ScreenChange(rows_added=3, rows_changed=2), None),
    (ScreenChange(), None),
])  # fmt: skip
def test_plan_stale(change: ScreenChange, want: StaleAnswer | None) -> None:
    assert stale_guess(stale_q(change)) is want
