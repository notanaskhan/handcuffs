"""F193 steps 8, 9, 10 and D4a: Rehearsal follows a running app with zero acts and stops at a not-running or
would-confirm one; Private mode never moves; no switch cap, but bouncing between the same apps with no other
work pauses (`bounces` table); a stop mid-move releases every claim."""

from types import SimpleNamespace
from typing import Any

import pytest

from hc.session import retarget
from hc.session import run_text as text
from hc.session.replan import Progress
from unit.session.launch_session_support import entry
from unit.session.retarget_support import CHROME, NOTES_APP, TEXTEDIT, go, rig

# ADR 0067: the relaxed classes (delete, quit, high-risk apps) are the asking action here: [asks] on.
pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("no_lost_tasks"), pytest.mark.asks_on]
CLI = "agt_cli"


def zero_acts(run: Any) -> None:
    assert run.link.act_messages() == []


async def test_running_app_moves_in_rehearsal() -> None:  # step 8
    run, claims = await rig(live=False)
    got = await go(run, ['launch "TextEdit"'], ['put e3 "hello" at end'])
    assert got.code == text.EXIT_OK, got.err
    assert any('open "TextEdit" (com.apple.TextEdit)' in x and "(would do)" in x for x in got.out)
    assert run.link.asked[:2] == ["com.apple.Notes", "com.apple.TextEdit"]
    assert claims.calls[1:3] == [("claim", CLI, "com.apple.TextEdit"), ("release", CLI, "com.apple.notes")]
    planned = [r for r in run.records() if r.get("event") == "planned" and r.get("verb") == "put"]
    assert [r["app"] for r in planned] == ["com.apple.TextEdit"]
    zero_acts(run)


async def test_not_running_app_stops_rehearsal() -> None:  # step 8, M13
    run, claims = await rig(live=False)
    got = await go(run, ['launch "Safari"'], ['put e3 "x" at end'])
    assert got.code == text.EXIT_OK and len(got.provider.requests) == 1
    assert "[cli · Notes] would open Safari; Rehearsal stops here because Safari isn't open" in got.out
    assert [c[0] for c in claims.calls] == [
        "claim",
        "release",
    ] and run.session.target.bundle_id == "com.apple.Notes"
    zero_acts(run)


async def test_high_risk_launch_stops_rehearsal() -> None:  # M39
    run, claims = await rig(entry("com.apple.Terminal", "Terminal", 900), NOTES_APP, live=False)
    got = await go(run, ['launch "Terminal"'], ['put e3 "x" at end'])
    assert got.code == text.EXIT_OK and len(got.provider.requests) == 1
    assert "[cli · Notes] Rehearsal stops here: opening Terminal needs your OK" in got.out
    assert ("claim", CLI, "com.apple.Terminal") not in claims.calls
    assert not any(r.get("span") == "retarget" for r in run.spans.rows)
    zero_acts(run)


async def test_twenty_distinct_running_apps_no_work() -> None:  # step 10, M17
    apps = [entry(f"com.example.app{i}", f"Ledger {i}", 1000 + i) for i in range(1, 21)]
    run, claims = await rig(*apps, NOTES_APP, live=False)
    got = await go(run, *([f'launch "Ledger {i}"'] for i in range(1, 21)))
    assert got.code == text.EXIT_OK, got.err
    assert run.session.target.bundle_id == "com.example.app20"
    pairs = [c for c in claims.calls[1:-1]]
    assert len(pairs) == 40 and all(pairs[k][0] == "claim" and pairs[k + 1][0] == "release"
                                    for k in range(0, 40, 2))  # fmt: skip
    assert claims.claims() == {}
    zero_acts(run)


async def test_two_app_bounce_pauses() -> None:  # D4a, M27, M28, M30
    run, claims = await rig(live=False)
    got = await go(run, ['launch "TextEdit"'], ['launch "Notes"'], ['launch "TextEdit"'], ['launch "Notes"'])
    assert got.code == text.EXIT_TURN
    assert any("paused: switching between the same apps" in line for line in got.err)
    assert any('"why":"switching"' in line for line in got.out)
    assert len(got.provider.requests) == 3  # paused on the 3rd move, before a 4th observe or request
    assert claims.claims() == {}


async def test_work_resets_the_window() -> None:  # D4a, M29
    run, _ = await rig(live=False)
    turns = [['put e3 "a" at end', 'launch "TextEdit"'], ['put e3 "b" at end', 'launch "Notes"']] * 5
    got = await go(run, *turns)
    assert got.code == text.EXIT_OK, got.err
    assert not any("paused" in line for line in got.err)


async def test_same_launches_never_run_on() -> None:  # § 3.2 row 17, M31
    run, claims = await rig(live=False)
    got = await go(run, *(['launch "Notes"'] for _ in range(11)))
    assert got.code == text.EXIT_TURN and len(got.provider.requests) == 3
    assert [c[0] for c in claims.calls] == ["claim", "release"]


async def test_bounce_table() -> None:  # D4a, M27
    assert retarget.bounces(["a", "b", "a", "b"])
    assert retarget.bounces(["a", "b", "c", "a"])
    assert retarget.bounces(["a", "a", "a", "a"])
    assert not retarget.bounces(["a", "b", "a"])
    assert not retarget.bounces(["a", "b", "c", "d"])
    assert not retarget.bounces([f"x{i}" for i in range(21)])


async def test_move_refuses_another_bundle_in_private() -> None:  # step 9, M12
    run, claims = await rig(private=True)
    io = SimpleNamespace(out=print, clock=run.session._clock, timing=None)
    got = await retarget.move(run.session, io, retarget.Move("com.google.Chrome", "Google Chrome", False, 0),
                              Progress())  # fmt: skip
    assert isinstance(got, retarget.Outcome) and got.code == text.EXIT_TURN
    assert run.session.target.bundle_id == "com.apple.Notes" and claims.calls == []


async def test_launch_of_the_private_app_is_same() -> None:  # step 9
    run, claims = await rig(private=True)
    got = await go(run, ['launch "Notes"'])
    assert "already in Notes (com.apple.Notes)" in got.provider.requests[1].prompt
    assert [c[0] for c in claims.calls] == ["claim", "release"]


@pytest.mark.parametrize("at", ["after_claim", "after_hold", "after_release"])
async def test_stop_between_each_move_step(at: str, monkeypatch: pytest.MonkeyPatch) -> None:  # M15, M38
    run, claims = await rig(CHROME, TEXTEDIT, NOTES_APP)
    session = run.session
    real_claim, real_release = claims.claim, claims.release

    def claim(agent: Any, app: Any) -> None:
        real_claim(agent, app)
        if at == "after_claim" and app.bundle_id == "com.google.Chrome":
            session.stop_switch.stop("esc")

    def release(agent: Any, bundle_id: str) -> bool:
        got = real_release(agent, bundle_id)
        if at == "after_release" and session.target.bundle_id == "com.apple.Notes":
            session.stop_switch.stop("esc")
        return got

    async def hold(*_: Any, **__: Any) -> None:
        if at == "after_hold":
            session.stop_switch.stop("esc")

    monkeypatch.setattr(claims, "claim", claim, raising=False)
    monkeypatch.setattr(claims, "release", release, raising=False)
    monkeypatch.setattr(retarget, "release_bounded", hold)
    got = await go(run, ['launch "Google Chrome"'], ['put e3 "x" at end'])
    assert got.code == text.EXIT_STOPPED and session.target.bundle_id == "com.apple.Notes"
    assert claims.claims() == {} and session.claimed == set()
    assert len(got.provider.requests) == 1
