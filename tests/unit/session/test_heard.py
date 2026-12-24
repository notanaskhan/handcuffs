"""ADR 0081 security pass: hc.session.heard keeps GateContext.asked NOTHING until the read lands, removes
asked sends at once on a held follow-up, spends the budget and taints on a stray recipient."""

import asyncio

from hc.safety.asked import NOTHING
from hc.session import heard
from unit.cu.cu_support import FakeCu, FakeReader, rig, sends_to


def test_the_read_lands_only_when_ready_and_follow_ups_can_only_remove() -> None:
    session = rig(FakeCu()).session

    async def go() -> None:
        heard.begin(session, "message Sam hi", FakeReader(sends_to("Sam")))
        assert session.ctx.asked == NOTHING  # cards until the read lands
        await heard.ready(session)
        assert session.ctx.asked.send_runs and session.ctx.asked.names == ("Sam",)
        heard.add(session, "wait")
        assert not session.ctx.asked.send_runs  # the override, before any new read
        await heard.ready(session)
        assert not session.ctx.asked.send_runs

    asyncio.run(go())


def test_spent_and_taint() -> None:
    session = rig(FakeCu()).session

    async def go() -> None:
        heard.begin(session, "message Sam and Priya", FakeReader(
            {"sends": [{"recipients": ["Sam"], "source": "named", "count_estimate": 1},
                       {"recipients": ["Priya"], "source": "named", "count_estimate": 1}],
             "negated_or_held": False, "question": False}))  # fmt: skip
        await heard.ready(session)
        heard.spent(session)
        assert session.ctx.asked.send_runs and session.ctx.asked.budget == 1
        heard.taint(session)
        assert not session.ctx.asked.send_runs

    asyncio.run(go())


def test_no_reader_means_no_asked_sends() -> None:
    session = rig(FakeCu()).session

    async def go() -> None:
        heard.begin(session, "message Sam hi")
        await heard.ready(session)
        assert session.ctx.asked == NOTHING

    asyncio.run(go())
