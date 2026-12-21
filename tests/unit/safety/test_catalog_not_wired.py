"""F191 Rev 1 R6: the catalog does not widen the gate in F191 (F192 wires it). A session whose TaskApps holds
Google Chrome still denies a planner `launch "Google Chrome"` as `deny.not_allowed`, with nothing sent."""

import pytest

from hc.core.action import Action, Verb
from hc.core.ids import ActionId, TurnId
from hc.session.session import RUN_AGENT
from unit.session.apps_support import CHROME, NOTES, answer, ids, rig
from unit.session.run_support import FakeLink, new_session

pytestmark = pytest.mark.usefixtures("no_lost_tasks")


@pytest.mark.asyncio
async def test_catalog_does_not_widen_gate() -> None:
    lines: list[str] = []
    session = new_session(lines, target=NOTES)
    link = FakeLink(None)
    apps = rig()
    session.apps = apps.apps
    await apps.apps.start()
    apps.apps.deliver(answer(ids(apps)[0], CHROME))
    apps.stop[0] = True
    catalog = await apps.apps.current()
    assert catalog.by_bundle_id("com.google.Chrome") is not None  # the catalog holds Chrome
    assert session.claim_target() is None
    launch = Action(id=ActionId.new(), agent=RUN_AGENT, app=NOTES, verb=Verb.LAUNCH, target=None,
                    args={"app": "Google Chrome"}, turn=TurnId("trn_t"), line_no=1)  # fmt: skip
    done = await session.submit(launch)
    assert done.event == "denied" and done.decision.rule_ids == ("deny.not_allowed",)
    assert done.sent is False and done.act is None
    assert [a.bundle_id for a in session.ctx.allowed_apps] == ["com.apple.Notes"]
    assert link.sent == []
    assert any(line.startswith("denied: deny.not_allowed") for line in lines)
