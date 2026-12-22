"""F193 steps 1, 2, 4, 5 and § 3.2 row 1: a verified launch moves the task (claim new before releasing old,
the next observe names the new app, turn 2's actions carry it and go through the gate); no move without a
verified launch; a claim conflict changes nothing; launching the current app is `Same`."""

from types import SimpleNamespace
from typing import Any

import pytest

from hc.core.action import Verb
from hc.core.claims import ClaimConflict
from hc.core.ids import AgentId
from hc.core.refs import AgentRef, AppRef
from hc.session import retarget
from hc.session import run_text as text
from hc.session.replan import Progress
from hc.session.retarget_text import BAD_BUNDLE
from unit.session.launch_session_support import launch as launch_action
from unit.session.retarget_support import go, rig
from unit.session.run_support import NOTES, action

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("no_lost_tasks")]
CLI, OTHER = "agt_cli", AgentRef(id=AgentId("agt_other"), name="Other")
CHROME_ID = "com.google.Chrome"


def acts(run: Any) -> list[Any]:
    return run.link.act_messages()


async def test_live_launch_moves_the_task() -> None:  # step 1
    run, claims = await rig()
    got = await go(run, ['launch "Google Chrome"', 'put e3 "x" at end'], ['put e3 "flights to goa" at end'])
    assert got.code == text.EXIT_OK, got.err
    sent = acts(run)
    assert [a.body.args.op for a in sent] == ["launch", "insert"]  # the put after the launch never ran
    assert sent[1].body.app.bundle_id == CHROME_ID and sent[1].body.app.pid == 612
    assert not any(r.get("verb") == "put" and r.get("app") == "com.apple.Notes" for r in run.records())
    assert claims.calls[:3] == [("claim", CLI, "com.apple.Notes"), ("claim", CLI, CHROME_ID),
                                ("release", CLI, "com.apple.notes")]  # fmt: skip
    assert all(c[0] != "release_agent" for c in claims.calls)
    assert claims.claims() == {}  # every claim the task took is released at its end (D11)
    assert run.link.asked[:2] == ["com.apple.Notes", CHROME_ID]
    assert run.session.target.bundle_id == CHROME_ID
    assert run.session.ctx.allowed_apps == (run.session.target,)
    second = got.provider.requests[1].prompt
    assert "now in Google Chrome (com.google.Chrome)" in second
    assert any(line.startswith("[cli · Google Chrome]") for line in got.out)


async def test_launch_of_the_current_app_is_same() -> None:  # § 3.2 row 1, M25
    run, claims = await rig()
    got = await go(run, ['launch "Notes"'], ['put e3 "x" at end'])
    assert got.code == text.EXIT_OK
    assert [c for c in claims.calls if c[0] == "claim"] == [("claim", CLI, "com.apple.Notes")]
    assert "already in Notes (com.apple.Notes)" in got.provider.requests[1].prompt
    assert run.session.target.bundle_id == "com.apple.Notes"


@pytest.mark.parametrize("result", [("failed", "timeout"), ("failed", "ax_error"), ("unverifiable", None),
                                    ("refused", "expired"), ("refused", "busy")])  # fmt: skip
async def test_not_opened_replans_with_note(result: tuple[str, str | None]) -> None:  # step 4
    run, claims = await rig(results=[result])
    got = await go(run, ['launch "Google Chrome"'], [])
    assert run.session.target.bundle_id == "com.apple.Notes"
    assert ("claim", CLI, CHROME_ID) not in claims.calls
    status, reason = result
    why = status if reason is None else f"{status}: {reason}"
    assert (
        f"com.google.Chrome did not open ({why}); still in com.apple.Notes" in got.provider.requests[1].prompt
    )
    assert "[cli · Notes] Google Chrome didn't open; still in Notes" in got.out


@pytest.mark.parametrize("reason", ["not_armed", "bad_ticket"])  # web-act: wrong_app re-plans once
async def test_terminal_refusals_end_the_run(reason: str) -> None:  # step 4 (ADR 0060 terminal rows)
    run, claims = await rig(results=[("refused", reason)])
    got = await go(run, ['launch "Google Chrome"'])
    assert got.code == text.EXIT_TURN and len(got.provider.requests) == 1
    assert run.session.target.bundle_id == "com.apple.Notes"
    assert ("claim", CLI, CHROME_ID) not in claims.calls


async def test_not_opened_is_never_launched_again() -> None:  # M37; chrome-task: no identical relaunch
    run, _ = await rig(results=[("failed", "timeout")] * 5)
    got = await go(run, ['launch "Google Chrome"'], ['launch "Google Chrome"'], ['launch "Google Chrome"'])
    assert got.code == text.EXIT_TURN
    assert len(acts(run)) == 1
    assert any(line.endswith("could not: couldn't open Google Chrome.") for line in got.err)


async def test_claim_conflict_between_gate_and_result() -> None:  # step 5
    run, claims = await rig()
    run.link.after_act[0] = lambda: claims.claim(OTHER, AppRef(bundle_id=CHROME_ID, pid=None, name="x"))
    got = await go(run, ['launch "Google Chrome"'])
    assert got.code == text.EXIT_CLAIM and text.CLAIM_CONFLICT in got.err
    assert "agt_other" not in got.text()
    assert run.session.target.bundle_id == "com.apple.Notes"
    assert claims.holder(CHROME_ID) == OTHER and claims.holder("com.apple.Notes") is None


@pytest.mark.parametrize("gate_id", ["com.apple.TextEdit", None, "bad id!"])
async def test_bundle_mismatch_does_not_move(gate_id: str | None) -> None:  # M5: fail closed, exit 11
    run, _ = await rig()
    launch = launch_action("Google Chrome")
    args = SimpleNamespace(bundle_id=CHROME_ID)
    act = SimpleNamespace(
        agent=str(launch.agent.id), body=SimpleNamespace(action_id=str(launch.id), args=args)
    )
    done = SimpleNamespace(decision=None, launch_bundle_id=gate_id, sent=True, status="verified", act=act,
                           event="ready")  # fmt: skip
    io = SimpleNamespace(out=print, clock=run.session._clock)
    got = retarget.decide(run.session, io, "[t]", done, launch)  # type: ignore[arg-type]
    assert got == retarget.Outcome(text.EXIT_TURN, stderr=BAD_BUNDLE)
    ok = SimpleNamespace(**{**vars(done), "launch_bundle_id": "com.google.chrome"})
    assert isinstance(retarget.decide(run.session, io, "[t]", ok, launch), retarget.Move)  # type: ignore[arg-type]


async def test_old_facts_die_after_a_move() -> None:  # step 2, M6, M7, M32, M33
    run, claims = await rig(live=False)
    session = run.session
    assert session.claim_target() is None
    io = type("IO", (), {"out": print, "clock": session._clock, "timing": None})()
    note = await retarget.move(session, io, retarget.Move(CHROME_ID, "Google Chrome", False, 0), Progress())
    assert note == "now in Google Chrome (com.google.Chrome)"
    assert session.ctx.allowed_apps == (session.target,) and session.target.bundle_id == CHROME_ID
    assert not session.resolver.knows("e3")
    assert claims.holder("com.apple.Notes") is None
    forged = await session.submit(action(Verb.TAP, "e3", app=NOTES))
    assert forged.event == "denied"
    with pytest.raises(ClaimConflict):
        claims.claim(OTHER, AppRef(bundle_id=CHROME_ID, pid=None, name="x"))
    session.release_claims()
    assert claims.claims() == {} and session.claimed == set()
