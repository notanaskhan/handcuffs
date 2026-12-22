"""F192 D7 and features.json step 9: Private mode resolves a launch only to its one app. Another app is
`deny.private_mode` with the private line; the private app itself is allowed; no `apps` request is sent and
the session never asks its TaskApps; a catalog in the context never widens Private mode."""

import pytest

from hc.core.clock import FakeClock
from hc.safety.gate import Outcome
from hc.session.session import Session, build_session
from hc.session.stop import StopSwitch
from unit.safety.launch_support import FAKE, FIXTURE, ctx, decide, launch
from unit.session.launch_session_support import CHROME, NOTES_APP, listed, run
from unit.session.run_support import NOTES

pytestmark = pytest.mark.usefixtures("no_lost_tasks")
TAG = "[cli · Notes]"
SAFARI = {"bundle_id": "com.apple.Safari", "name": "Safari", "pids": [], "installed": True}


def private_session() -> Session:
    sink: list[str] = []
    built = build_session(target=NOTES, self_bundle_ids=frozenset(), emit=sink.append, tickets=None,
                          clock=FakeClock(), ui_language="en", private=True, stop=StopSwitch())  # fmt: skip
    assert isinstance(built, Session)
    built.printed = sink  # type: ignore[attr-defined]
    return built


@pytest.mark.asyncio
async def test_other_app_is_private_mode_deny() -> None:  # M9
    spy = await listed(CHROME, SAFARI, NOTES_APP, private=True)
    session = private_session()
    spy.install(session)
    got = await run(session, 'launch "Safari"')
    (record,) = [r for r in got.events if r.get("verb") == "launch"]
    assert "deny.private_mode" in record["rule_ids"] and record["outcome"] == "deny"
    assert f"{TAG} can't open that app: Private mode works in one app only" in got.out
    assert spy.writes() == 0 and (spy.current, spy.refresh) == (0, 0)
    assert session.ctx.catalog is None


@pytest.mark.asyncio
async def test_private_app_itself_allows() -> None:
    spy = await listed(CHROME, NOTES_APP, private=True)
    session = private_session()
    spy.install(session)
    got = await run(session, 'launch "Notes"')
    record = next(
        r for r in got.events if r.get("verb") == "launch"
    )  # F193: `Same`, then the planner goes on
    assert record["would"] == "allow" and record["launch_bundle_id"] == "com.apple.Notes"
    assert spy.writes() == 0 and (spy.current, spy.refresh) == (0, 0)


def test_a_catalog_in_the_ctx_never_widens_private() -> None:  # M10
    context = ctx(FAKE, private_app=FIXTURE.bundle_id)
    d = decide(launch("Safari"), context)
    assert d.outcome is Outcome.DENY and "deny.private_mode" in d.rule_ids
    assert "launch.unknown" in d.rule_ids  # D7: hard-deny resolves only against the private app (M10)
    assert decide(launch("FixtureApp"), context).outcome is Outcome.ALLOW
