"""F061 evaluator FAIL item 1: a tracked stop (run_tracked cancels the turn) while the brain waits for a sent
act's result. The act went out, so it is settled at the run's end as unverifiable / stopped / maybe, with the
stopped `result:` line, one outcome record and the summary once; on the plain and the confirm path.
"""

import asyncio
from typing import Any

import pytest

from guardrails.action_path_drivers import YES
from hc.cli.out_hold import OutputHold
from hc.safety.stopped import STOPPED
from hc.session.act_send import RESULT_LINES
from hc.session.confirm import ConfirmQueue
from hc.session.live_confirm import LiveConfirm
from hc.session.stop import run_tracked
from unit.session.run_support import lines, turn
from unit.session.step_support import NO_REPLY, LiveRun
from unit.session.support import FakeAsyncClock, ScriptedPrompter
from unit.session.verify_support import TAG, kind, outcomes, rig, summaries

pytestmark = pytest.mark.asyncio
STOPPED_LINE = RESULT_LINES[STOPPED]


def card(run: LiveRun) -> LiveConfirm:
    queue = ConfirmQueue(ScriptedPrompter([YES]), clock=FakeAsyncClock())
    return LiveConfirm(queue, run.session, armed=run.session._dispatcher.armed_now,
                       out=OutputHold(lambda _s, _l: None), clock=FakeAsyncClock())  # fmt: skip


async def stopped_while_waiting(run: LiveRun, script: list[str], confirm: Any = None) -> int:
    switch = run.session.stop_switch
    work = turn(
        lines(*script), session=run.session, link=run.link, spans=run.spans, confirm=confirm, grace=5.0
    )

    async def outcome() -> Any:
        return (await work).outcome

    task = asyncio.create_task(run_tracked(switch, run.session.agent.id, outcome()))
    for _ in range(2000):
        if run.link.acts == 1:
            break
        await asyncio.sleep(0)
    assert run.link.acts == 1, "the act was never sent"
    await asyncio.sleep(0)
    switch.stop("gesture")
    got = await task
    return int(got.code)


async def test_a_tracked_stop_during_the_result_wait_settles_the_sent_act() -> None:
    run = rig([NO_REPLY])
    code = await stopped_while_waiting(run, ["tap e8", "tap e9"])
    assert code == 15
    assert kind(run) == [("unverifiable", "stopped", "maybe", "unverified")]
    assert outcomes(run)[0]["judged_source"] is None
    assert run.printed.count(STOPPED_LINE) == 1
    assert summaries(run) == [f"{TAG} steps: 1 couldn't check"]
    assert run.link.types().count("observe") == 2  # no after-observe, no check
    assert run.printed.index(STOPPED_LINE) < run.printed.index(summaries(run)[0])


async def test_a_tracked_stop_during_the_confirmed_act_wait_settles_it() -> None:
    run = rig([NO_REPLY])
    code = await stopped_while_waiting(run, ["tap e5", "tap e8"], confirm=card(run))
    assert code == 15
    assert kind(run) == [("unverifiable", "stopped", "maybe", "unverified")]
    assert run.printed.count(STOPPED_LINE) == 1
    assert summaries(run) == [f"{TAG} steps: 1 couldn't check"]


async def test_an_answered_act_leaves_nothing_unsettled() -> None:
    run = rig([("verified", None)])
    code = await stopped_while_waiting_after_answer(run)
    assert code == 0
    assert run.session.acts is not None and run.session.acts.take_written() is None
    assert run.printed.count(STOPPED_LINE) == 0


async def stopped_while_waiting_after_answer(run: LiveRun) -> int:
    done = await turn(lines("tap e8"), session=run.session, link=run.link, spans=run.spans)
    return int(done.code)
