"""interact (live 23:16, "open youtube and search for lo fi music" in Chrome while the human was in another
app): the client refused Chrome's `keys` act twice. Keystrokes go to the app in front, so before any `keys`
action in armed Live the app is put in front through the gated bring-forward (hc.session.input_front), then
the keys run; AX-only acts never steal focus. Full armed Live `hc run` turns on the F053 BfLink fake
client."""

import pytest

from hc.session import input_front
from hc.session import run_text as text
from unit.session.bf_support import BfLink, back, done, live_session, run

pytestmark = pytest.mark.asyncio


async def test_keys_with_another_app_in_front_bring_the_app_forward_first_then_run() -> None:
    link = BfLink(["ok"])  # on screen (reach ok) but another app has the keyboard
    result = await run(link, "keys cmd+t")
    types = link.types()
    assert types.count("bring_forward") == 1 and types.index("bring_forward") < types.index("act")
    (act,) = link.of("act")
    assert act.body.args.combo == "cmd+t"
    assert types[-1] == "bring_back"  # home comes back at the turn's end
    assert result.code == text.EXIT_OK, result.text()
    assert any(e.get("event") == "result" and e.get("status") == "verified" for e in result.events)


async def test_one_bring_per_turn_for_several_keys() -> None:
    link = BfLink(["ok"])
    await run(link, "keys cmd+t", "keys cmd+l", "keys escape")
    assert link.types().count("bring_forward") == 1 and len(link.of("act")) == 3


async def test_ax_only_acts_never_bring_the_app_forward() -> None:
    link = BfLink(["ok"])
    await run(link, "tap e1", 'put e7 "bread" at end')
    assert "bring_forward" not in link.types() and len(link.of("act")) == 2


async def test_rehearsal_never_brings_anything_forward() -> None:
    link = BfLink(["ok"])
    session, printed, _ = live_session(link=link, live=False)
    await run(link, "keys cmd+t", session=session, printed=printed)
    assert "bring_forward" not in link.types() and "act" not in link.types()


async def test_a_bring_that_fails_still_leaves_the_keys_to_the_clients_own_checks() -> None:
    link = BfLink(["ok"], bring=lambda m: done(m.body.action_id, "refused", reason="focus_changed"))
    result = await run(link, "keys cmd+t")
    assert link.types().count("bring_forward") == 1
    assert text.bf_line(text.BF_NOT_BACK, "Notes") in result.text()  # its own plain line


async def test_never_after_the_user_moved_away_from_a_hold() -> None:
    link = BfLink(["ok"], bring_back=lambda m: back(m.body.action_id, "left_alone", reason="user_moved"))
    session, printed, _ = live_session(link=link)
    await run(link, "keys cmd+t", session=session, printed=printed)
    assert session.focus.last_back == ("left_alone", "user_moved")
    session.focus.new_task = lambda: None  # type: ignore[method-assign]  # same task, next turn
    before = link.types().count("bring_forward")
    await run(link, "keys cmd+l", session=session, printed=printed)
    assert link.types().count("bring_forward") == before  # never fights the user


async def test_capped_per_task() -> None:
    link = BfLink(["ok"])
    session, printed, _ = live_session(link=link)
    await run(link, "keys cmd+t", session=session, printed=printed)
    session.focus.input_brings = input_front.MAX_INPUT_BRINGS
    session.focus.new_task = lambda: None  # type: ignore[method-assign]
    await run(link, "keys cmd+l", session=session, printed=printed)
    assert link.types().count("bring_forward") == 1
