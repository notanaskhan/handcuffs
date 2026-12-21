"""F063 the `hc run --live` undo offer (docs/sprints/F063.md § 0.3, Rev 2 V6/V11/V12, T16/T27).

After the task, while armed, the run offers to take back the agent's newest change on the run's terminal
(its Prompter). Only exactly `undo\\n` undoes; anything else ends the offer. LIFO, then it stops.
"""

import asyncio
from typing import Any

import pytest

from hc.act.journal import APPLIED, UNDONE
from hc.session import undo_offer
from hc.session import undo_text as ut
from hc.session.confirm_types import NoAnswer
from unit.act.journal_support import make_act
from unit.session.step_support import ROWS
from unit.session.support import HANG, FakeAsyncClock, ScriptedPrompter, settle
from unit.session.undo_support import AGENT, BEFORE, field, io_for, journal, status, typed, undo_rig

pytestmark = pytest.mark.asyncio
UNDO = b"undo\n"


async def offer(run: Any, answers: list[object], *, armed: Any = lambda: True,
                clock: FakeAsyncClock | None = None) -> ScriptedPrompter:  # fmt: skip
    prompter = ScriptedPrompter(answers)
    await undo_offer.offer(run.session, io_for(run), prompter, armed=armed, clock=clock or FakeAsyncClock(),
                           grace_s=0.2)  # fmt: skip
    return prompter


async def test_undo_takes_back_the_newest_change_then_offers_the_next() -> None:
    run = undo_rig(BEFORE + "more")
    typed(run, "more", 4)
    prompter = await offer(run, [UNDO])
    assert status(run) == UNDONE and len(run.link.act_messages()) == 1
    assert prompter.shown == [ut.offer_card("cli", "Notes", 4)]  # then nothing left: no second prompt


async def test_the_card_text_is_fixed_counts_code_points_and_never_mentions_the_text() -> None:
    card = ut.offer_card("cli", "Notes", ut.shown_count("hé😀"))
    assert card == ('undo: type "undo" and press Return to remove the 3 characters [cli · Notes] typed; '
                    "press Return to finish")  # fmt: skip


@pytest.mark.filterwarnings("ignore::pytest.PytestWarning")
def test_names_are_escaped_on_the_card_and_the_lines() -> None:
    """Rev 2 V11 (T27)."""
    bad = "Evil\x1b[31m\nApp"
    card = ut.offer_card("cli", bad, 2)
    line = ut.line(ut.UNDONE, "cli", bad, 2)
    for out in (card, line):
        assert "\x1b" not in out and "\n" not in out


@pytest.mark.parametrize(
    "answer", [b"\n", b"y\n", b"Y\n", b"u\n", b"yes\n", b"undo \n", b"UNDO\n", b"undo", NoAnswer.EOF,
               NoAnswer.TOO_LONG,
               NoAnswer.UNAVAILABLE],
)  # fmt: skip
async def test_anything_but_exactly_undo_sends_nothing(answer: object) -> None:
    run = undo_rig()
    typed(run, "more", 4)
    prompter = await offer(run, [answer])
    assert run.link.sent == [] and status(run) == APPLIED and len(prompter.shown) == 1


async def test_no_answer_before_the_timeout_sends_nothing() -> None:
    run = undo_rig()
    typed(run, "more", 4)
    clock = FakeAsyncClock()
    prompter = ScriptedPrompter([HANG])
    task = asyncio.ensure_future(
        undo_offer.offer(run.session, io_for(run), prompter, armed=lambda: True, clock=clock, grace_s=0.2)
    )
    await settle()
    clock.advance(undo_offer.TIMEOUT_S)
    await asyncio.wait_for(task, 2)
    assert run.link.sent == [] and prompter.cancelled == 1


async def test_two_undos_in_a_row_are_lifo() -> None:
    run = undo_rig(BEFORE + "moreeggs")
    typed(run, "more", 4, "act_a")
    typed(run, "eggs", 8, "act_b")

    def after_first(i: int, body: Any) -> Any:  # the client removed "eggs" with the first undo
        if i >= 2:
            elements = [e for e in body.elements if e.ref != "e7"]
            from hc.wire.observe import Element

            return body.model_copy(
                update={"elements": [*elements, Element.model_validate(field(BEFORE + "more"))]}
            )
        return body

    run.link.change = after_first
    prompter = await offer(run, [UNDO, UNDO])
    assert (status(run, "act_a"), status(run, "act_b")) == (UNDONE, UNDONE)
    assert [a.body.args.location for a in run.link.act_messages()] == [8, 4]
    assert len(prompter.shown) == 2


async def test_an_entry_that_cant_be_undone_is_explained_once_without_a_prompt() -> None:
    run = undo_rig()
    typed(run, "more", 4)
    journal(run).record(make_act(op="keys", action_id="act_k", agent=AGENT), 1)
    prompter = await offer(run, [UNDO])
    assert prompter.shown == [] and run.link.sent == []
    assert prompter.notices == [ut.line("blocked", "cli", "Notes", 0)]


async def test_nothing_to_undo_says_nothing() -> None:
    run = undo_rig(rows=list(ROWS))
    prompter = await offer(run, [UNDO])
    assert prompter.shown == [] and prompter.notices == [] and run.link.sent == []


async def test_no_offer_and_no_undo_when_live_is_not_armed() -> None:
    """Rev 2 V6: checked at offer time and again right before the undo."""
    run = undo_rig()
    typed(run, "more", 4)
    prompter = await offer(run, [UNDO], armed=lambda: False)
    assert prompter.shown == [] and run.link.sent == []
    answers = iter([True, False])
    run2 = undo_rig()
    typed(run2, "more", 4)
    prompter2 = await offer(run2, [UNDO], armed=lambda: next(answers, False))
    assert len(prompter2.shown) == 1 and run2.link.sent == []


@pytest.mark.parametrize(
    ("value", "results"),
    [
        (BEFORE + "mXre", ()),  # the brain sees the edit: `changed`, no act
        (None, (("refused", "stale"),)),  # the client's expect check: `changed`
        (None, (("refused", "focus_changed"),)),  # `not_done`
        (None, (("unverifiable", None),)),  # `maybe`: the entry is now uncertain
    ],
)
async def test_a_change_that_wasnt_undone_ends_the_offer(value: str | None, results: Any) -> None:
    """Evaluator MEDIUM 3: only `undone` goes on to the next offer; any other end stops the offer, so the
    same card never comes back."""
    run = undo_rig(value, results=results)
    typed(run, "more", 4)
    prompter = await offer(run, [UNDO, UNDO, UNDO])
    assert len(prompter.shown) == 1 and len(run.link.act_messages()) <= 1
