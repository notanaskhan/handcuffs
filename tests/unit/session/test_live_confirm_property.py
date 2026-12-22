"""F183 step 5 property (exhaustive, no new dependency): no act is ever sent without an exact `y⏎`/`Y⏎` typed
for
its own card, whatever the tier (must or heads-up, the CLI shows both as must) and whatever the answer.

Every confirm-class tier the rig's table offers (`tap e5`: always_confirm.send must; `tap e10`: heads-up
risk.reversible_change; `keys cmd+q`: always_confirm.quit must, first line only since focus goes stale after
a tap) is crossed with every answer kind; two-card turns cross the first and second answers. Expected acts =
the number of leading cards answered exactly yes (a non-yes ends the turn).
"""

import asyncio
import itertools
from typing import Any

import pytest

from guardrails.action_path_drivers import Case
from hc.session.confirm import TIMEOUT_S
from hc.session.confirm_types import NoAnswer
from unit.session.live_confirm_support import Rec
from unit.session.support import HANG

# ADR 0067: the relaxed classes (delete, quit, high-risk apps) are the asking action here: [asks] on.
pytestmark = [pytest.mark.asyncio, pytest.mark.asks_on]
YESES = (b"y\n", b"Y\n")
ANSWERS: tuple[object, ...] = (
    b"y\n", b"Y\n", b"n\n", b"N\n", b"\n", b"Y \n", b"yes\n", b"y", b"y\r\n", b" y\n",
    NoAnswer.EOF, NoAnswer.TOO_LONG, NoAnswer.UNAVAILABLE, NoAnswer.EARLY, "timeout", "raises",
)  # fmt: skip
SINGLE = ("tap e5", "tap e10", "keys cmd+q")
PAIR_ANSWERS = (b"y\n", b"n\n", b"y", NoAnswer.EOF, "timeout", "raises")


def scripted(answer: object) -> object:
    if answer == "timeout":
        return HANG
    if answer == "raises":
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        future.set_exception(RuntimeError("prompter broke"))
        future.exception()  # retrieved here: a card that never shows must not log "never retrieved"
        return future
    return answer


def expected_acts(answers: tuple[object, ...]) -> int:
    return len(list(itertools.takewhile(lambda a: a in YESES, answers)))


async def drive(monkeypatch: pytest.MonkeyPatch, script: tuple[str, ...], answers: tuple[object, ...]) -> Rec:
    rec = Rec(
        monkeypatch, Case("property", script, 0, answers=tuple(scripted(a) for a in answers), wired=True)
    )
    task = rec.task(*script)
    advanced: set[int] = set()
    while not task.done():
        await asyncio.sleep(0)
        shown = rec.prompts()
        if shown and answers[shown - 1] == "timeout" and shown not in advanced and rec.r.queue._active:
            advanced.add(shown)
            rec.r.clock.advance(TIMEOUT_S)
    await task
    return rec


@pytest.mark.parametrize("line", SINGLE)
@pytest.mark.parametrize("answer", ANSWERS, ids=repr)
async def test_one_card(monkeypatch: pytest.MonkeyPatch, line: str, answer: object) -> None:
    rec = await drive(monkeypatch, (line,), (answer,))
    assert rec.prompts() == 1
    # interact (input_front): a keys line first brings its app forward (its own bring_forward ticket)
    built = [b for b in rec.r.log.built if getattr(b, "type", None) == "act"]
    assert len(built) == len([t for t in rec.r.log.minted if t.kind == "act"]) == expected_acts((answer,))


@pytest.mark.parametrize(("first", "second"), list(itertools.product(PAIR_ANSWERS, PAIR_ANSWERS)), ids=repr)
async def test_two_cards(monkeypatch: pytest.MonkeyPatch, first: object, second: object) -> None:
    rec = await drive(monkeypatch, ("tap e5", "tap e10"), (first, second))
    want = expected_acts((first, second))
    assert len(rec.r.log.built) == len(rec.r.log.minted) == want
    assert rec.prompts() == (2 if first in YESES else 1)  # no second card after a non-yes
