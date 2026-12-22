"""web-act: a focus-moving key, then `put focus`, on the armed Live rig (real Session, Gate, Dispatcher,
tickets; fake client and planner). Live 2026-12-22 (Chrome, three windows): after cmd+t the planner put into a
background window's address bar and the act failed; the prompt now says to type with `put focus` after
cmd+t / cmd+l / cmd+f / cmd+k, and SCREEN shows only the front window's controls."""

from typing import Any

import pytest

from hc.session import run_text as text
from unit.session.step_support import Turns, live_rig, play

pytestmark = pytest.mark.asyncio
FP = "fp_" + "f" * 16


def _address_bar_focused(index: int, body: Any) -> Any:
    """From the step observe after cmd+t on, a new tab's address bar is the one focused, editable row."""
    if index < 2:
        return body
    rows = [e.model_copy(update={"flags": [f for f in e.flags if f != "focused"]}) for e in body.elements]
    bar = body.elements[-1].model_copy(update={"ref": "e40", "fingerprint": FP, "role": "AXTextField",
                                               "label": "Address and search bar",
                                               "flags": ["enabled", "focused", "editable"]})  # fmt: skip
    return body.model_copy(update={"elements": [*rows, bar]})


async def test_cmd_t_then_put_focus_then_return_runs_and_finishes() -> None:
    run = live_rig(change=_address_bar_focused)
    planner = Turns(["keys cmd+t", 'put focus "youtube.com" replace', "keys return", "wait 1000", "look"],
                    ['done "Opened YouTube"'])  # fmt: skip
    got = await play(run, planner, loop=True, limit_s=30)
    assert got.code == text.EXIT_OK, got.err
    assert [r for r in run.records() if r.get("event") == "denied"] == [], run.records()
    ops = [a.body.args.op for a in run.link.act_messages()]
    assert ops[:2] == ["keys", "set"]  # cmd+t, then the put into the newly focused field: never plan_stale
    assert len(planner.requests) == 2


async def test_chrome_cmd_t_put_focus_and_return_just_run_in_one_reply() -> None:
    """Live 00:56 (Chrome, several windows): "Not allowed: press keys" for the Return right after a type. After
    cmd+t, `put focus` types into the new tab's pinned address bar and the Return there is the omnibox Return:
    no card, no refusal, all in one reply."""
    from unit.session.chrome_support import ADDRESS, CHROME, chrome_screen
    from unit.session.test_chrome_tasks import acts, screens

    run = live_rig(target=CHROME, reply=chrome_screen("blank"))
    screens(run, [(0, "blank", None, None), (1, "new_tab", ADDRESS, None),
                  (2, "new_tab", ADDRESS, "youtube.com"), (3, "youtube", None, None)])  # fmt: skip
    planner = Turns(['keys cmd+t', 'put focus "youtube.com" replace', "keys return", "wait 1000", "look"],
                    ['done "Opened YouTube"'])  # fmt: skip
    got = await play(run, planner, loop=True, limit_s=30, task="open youtube in chrome")
    assert got.code == text.EXIT_OK, (got.err, run.denied_rules())
    assert run.denied_rules() == []
    assert [op for op, _ in acts(run)] == ["keys", "set", "keys"]
    assert len(planner.requests) == 2
