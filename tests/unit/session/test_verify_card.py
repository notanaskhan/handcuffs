"""F061 T26 (docs/sprints/F061.md Rev 2 § 11.3): the confirm path records every sent act before any return.

Wired Live card run (live_confirm_support.Rec). The rig has no act sender, so the confirmed path is wrapped to
stand for one: the act goes out, then a stop lands while the brain waits for its result.
"""

from dataclasses import replace
from typing import Any

import pytest

from guardrails.action_path_drivers import YES, Case
from hc.act.dispatcher import Dispatched
from hc.safety.stopped import STOPPED
from unit.session.live_confirm_support import Rec, records

pytestmark = pytest.mark.asyncio


async def test_yes_then_a_stop_during_the_wait_is_recorded_once(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Rec(monkeypatch, Case("yes", ("tap e5", "tap e8"), 1, answers=(YES,), wired=True))
    session = rec.r.session
    real = session.submit_confirmed

    async def sent_then_stopped(grant: Any, action: Any) -> Dispatched:
        done = await real(grant, action)
        assert done.event == "ready" and done.act is not None
        session.stop_switch.stop("gesture")
        return replace(done, sent=True, status=STOPPED)

    monkeypatch.setattr(session, "submit_confirmed", sent_then_stopped)
    run = await rec.play("tap e5", "tap e8")
    assert run.code == 15
    found = [(r["kind"], r["cause"], r["judged"]) for r in records(run) if r.get("event") == "outcome"]
    assert found == [("unverifiable", "stopped", "unverified")]
    assert [line for line in run.out if " steps: " in line] == ["[cli · Notes] steps: 1 couldn't check"]
    assert run.link.types().count("observe") == 3  # turn, step, the re-check after Yes: no after-observe
