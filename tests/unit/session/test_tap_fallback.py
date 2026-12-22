"""pointer-click (ADR 0071; live 02:35, "open YouTube in Chrome and search for lo-fi music": `tap` "YouTube"
failed `unsupported` four times, re-planned each time). A tap the client can only do with the real pointer
brings its app forward first (input_front's gated rebring); a target that still fails `unsupported` with the
app in front is never tapped again this task: the planner is told, in fixed words, to try another way."""

from typing import ClassVar

import pytest

from hc.session import input_front, tap_fallback
from hc.session.replan import Retry, Why, retry_note
from unit.session import bf_support
from unit.session.bf_support import BfLink, live_session, run
from unit.session.run_support import element

pytestmark = pytest.mark.asyncio

TILE = element("e9", "AXGroup", "YouTube")
ROWS = [*bf_support.ROWS, TILE, element("e11", "AXSlider", "Volume"),
        element("e12", "AXGroup", "Password", secure=True)]  # fmt: skip


@pytest.fixture(autouse=True)
def _rows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bf_support, "ROWS", ROWS)


async def test_a_tap_only_the_pointer_can_do_brings_the_app_forward_first() -> None:
    link = BfLink(["ok"])
    await run(link, "tap e9")
    types = link.types()
    assert types.count("bring_forward") == 1 and types.index("bring_forward") < types.index("act")
    assert types[-1] == "bring_back"


async def test_presses_text_fields_value_setters_and_secure_rows_never_bring_anything() -> None:
    link = BfLink(["ok"])
    await run(link, "tap e1", "tap e7", "tap e11")
    assert "bring_forward" not in link.types()


async def test_rehearsal_never_brings_for_a_tap() -> None:
    link = BfLink(["ok"])
    session, printed, _ = live_session(link=link, live=False)
    await run(link, "tap e9", session=session, printed=printed)
    assert "bring_forward" not in link.types()


async def test_an_unclickable_target_is_never_tapped_again_and_the_planner_is_told() -> None:
    link = BfLink(["ok"], act_status="failed", act_reason="unsupported")
    result = await run(link, "tap e9")  # every planner turn replays the same line
    assert len(link.of("act")) == 1  # the identical tap after it is never dispatched
    assert len(result.provider.prompts) >= 2
    assert all(tap_fallback.UNCLICKABLE_NOTE in p for p in result.provider.prompts[1:])
    assert "YouTube" not in tap_fallback.UNCLICKABLE_NOTE
    assert result.session.focus.unclickable == {"fp_0000000000000009"}


async def test_a_press_that_failed_out_of_front_is_brought_forward_once_then_given_up() -> None:
    link = BfLink(["ok"], act_status="failed", act_reason="unsupported")
    session, printed, _ = live_session(link=link)
    session.focus.new_task = lambda: None  # type: ignore[method-assign]  # same task across the runs
    await run(link, "tap e1", session=session, printed=printed)
    assert len(link.of("act")) == 2 and link.types().count("bring_forward") == 1  # 2nd try in front
    assert session.focus.unclickable == {"fp_0000000000000001"}


async def test_the_note_is_fixed_and_rides_beside_the_failure_note() -> None:
    retry = tap_fallback.blocked_retry(_Blocked(), _tap(), 3)
    assert isinstance(retry, Retry) and retry.why is Why.FAILED and retry.step == 3
    assert retry.hint == tap_fallback.UNCLICKABLE_NOTE
    assert "(unsupported)" in retry_note(retry, done=1, consecutive=1)


async def test_the_bring_shares_input_fronts_cap() -> None:
    link = BfLink(["ok"])
    session, printed, _ = live_session(link=link)
    session.focus.input_brings = input_front.MAX_INPUT_BRINGS
    session.focus.new_task = lambda: None  # type: ignore[method-assign]
    await run(link, "tap e9", session=session, printed=printed)
    assert "bring_forward" not in link.types()


class _Focus:
    unclickable: ClassVar[frozenset[str]] = frozenset({"fp_x"})


class _Resolver:
    @staticmethod
    def fingerprint(ref: str) -> str:
        return "fp_x"


class _Blocked:
    focus = _Focus()
    resolver = _Resolver()


def _tap() -> object:
    from hc.core.action import Verb
    from unit.session.run_support import action

    return action(Verb.TAP, "e9")
