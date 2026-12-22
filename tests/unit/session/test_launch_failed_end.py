"""chrome-task (coordinator, live 2026-12-22): "open chrome" ran launch 3 times, each failed (client launch
not verified), and the bar ended "Could not do it: every step was not allowed". Failed steps are not
denials, and a launch of an app that already failed to open in this task is not planned again: the task
ends with one human sentence."""

from typing import Any

import pytest

from hc.app.progress import Counts, ProgressFeed
from hc.app.result import classify
from hc.session import run_text as text
from hc.session.retarget_text import LAUNCH_FAILED_NOTE
from unit.session.retarget_support import go, rig
from unit.session.step_support import Turns, play

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("no_lost_tasks")]


def feed_of(run: Any) -> ProgressFeed:
    sent: list[Any] = []
    feed = ProgressFeed("tsk_A1b2C3d4E5f6G7h8", sent.append, live=True)
    feed.bind(run.session)
    for line in run.printed:
        feed(line)
    return feed


async def test_a_launch_of_an_app_that_failed_to_open_is_not_planned_again() -> None:
    run, _ = await rig(results=[("failed", "timeout")] * 5)
    got = await play(run, Turns(*[['launch "Google Chrome"']] * 4, []), loop=True)
    launches = [a for a in run.link.act_messages() if a.body.args.op == "launch"]
    assert len(launches) == 1  # the identical launch is never sent again: the task ends instead
    assert got.code == text.EXIT_TURN
    assert any(line.endswith("couldn't open Google Chrome.") for line in got.out + got.err), got.out + got.err
    ends = [r for r in run.records() if r.get("event") == "task_end"]
    assert [e["end"] for e in ends] == ["could_not"]


async def test_the_replan_note_says_not_to_launch_it_again() -> None:
    run, _ = await rig(results=[("failed", "timeout")])
    got = await go(run, ['launch "Google Chrome"'], [])
    assert LAUNCH_FAILED_NOTE in got.provider.requests[1].prompt


async def test_failed_launches_are_launch_failed_with_the_app_name_not_all_denied() -> None:
    run, _ = await rig(results=[("failed", "timeout")] * 5)
    got = await play(run, Turns(*[['launch "Google Chrome"']] * 4, []), loop=True)
    feed = feed_of(run)
    assert classify("turn", got.code, feed.counts, None) == ("failed", "launch_failed")
    assert feed.counts.failed_app == "Google Chrome"


async def test_failed_steps_are_steps_failed_and_gate_denials_stay_all_denied() -> None:
    assert classify("turn", 0, Counts(denied=2, act_failed=2), None) == ("failed", "steps_failed")
    assert classify("turn", 0, Counts(denied=2, act_failed=1), None) == ("failed", "all_denied")
    assert classify("turn", 0, Counts(denied=1), None) == ("failed", "all_denied")
    launch = Counts(denied=1, act_failed=1, launch_failed=1)
    assert classify("turn", 0, launch, None) == ("failed", "launch_failed")
