"""F193 D3a, D10, D3 (per-app bring-forward), D9: a cold launch settles with bounded, stop-checked
re-observes; one `retarget` span per move (bundle ids, never a name); the bring-forward allowance is per
app per task; the card's re-bring and the app tree's task bar follow the new app."""

from typing import Any

import pytest

from hc.session import retarget
from hc.session import run_text as text
from hc.session.session_focus import FocusState
from unit.session.retarget_support import go, rig

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("no_lost_tasks")]
SAFARI_ID = "com.apple.Safari"


@pytest.fixture(autouse=True)
def no_wait(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(retarget, "sleep", sleep)
    return waits


def spans(run: Any) -> list[dict[str, Any]]:
    return [r for r in run.spans.rows if r.get("span") == "retarget"]


async def test_settles_after_two_off_space(no_wait: list[float]) -> None:  # § 3.2 row 18
    run, _ = await rig()
    run.link.reach[SAFARI_ID] = ["off_space", "off_space"]
    got = await go(run, ['launch "Safari"'], ['put e3 "x" at end'])
    assert got.code == text.EXIT_OK, got.err
    assert run.link.asked.count(SAFARI_ID) >= 3 and no_wait == [0.2, 0.2]
    (span,) = spans(run)
    assert span["app"] == SAFARI_ID and span["from_app"] == "com.apple.Notes" and span["outcome"] == "ok"
    assert "Safari" not in {str(v) for v in span.values()}


async def test_settle_is_bounded(no_wait: list[float]) -> None:  # § 3.2 row 19, M34
    run, _ = await rig()
    run.link.reach[SAFARI_ID] = ["off_space"] * 50
    got = await go(run, ['launch "Safari"'])
    assert got.code == 4 and len(no_wait) == retarget.SETTLE_MAX_MS // retarget.SETTLE_EVERY_MS
    assert run.link.asked.count(SAFARI_ID) == len(no_wait) + 1


async def test_stop_during_the_settle(monkeypatch: pytest.MonkeyPatch) -> None:  # § 3.2 row 20, M35
    run, claims = await rig()
    run.link.reach[SAFARI_ID] = ["off_space"] * 50

    async def sleep(_: float) -> None:
        run.session.stop_switch.stop("esc")

    monkeypatch.setattr(retarget, "sleep", sleep)
    got = await go(run, ['launch "Safari"'])
    assert got.code == text.EXIT_STOPPED and run.link.asked.count(SAFARI_ID) == 1
    assert claims.claims() == {}


async def test_running_app_switch_does_not_settle(no_wait: list[float]) -> None:  # § 3.2 row 21
    run, _ = await rig()
    run.link.reach["com.apple.TextEdit"] = ["off_space"]
    got = await go(run, ['launch "TextEdit"'])
    assert got.code == 4 and no_wait == [] and run.link.asked.count("com.apple.TextEdit") == 1


async def test_same_and_stay_record_none() -> None:
    run, _ = await rig(results=[("verified", None), ("failed", "timeout")])
    await go(run, ['launch "Notes"'], ['launch "Google Chrome"'])
    assert spans(run) == []


async def test_tried_apps_per_app() -> None:  # § 3.2 row 22, M10, M36
    focus = FocusState(ask_first=False)
    focus.tried_apps.add("com.apple.notes")
    assert focus.tried("com.apple.Notes") and not focus.tried("com.google.Chrome")
    focus.new_task()
    assert not focus.tried("com.apple.Notes")


async def test_card_rebring_and_task_bar_follow_the_new_app(monkeypatch: pytest.MonkeyPatch) -> None:
    run, _ = await rig()
    seen: list[str] = []
    run.session.on_retarget = lambda app: seen.append(app.bundle_id)
    rebrung: list[str] = []

    async def rebring(session: Any, io: Any, target: Any, *, refuse: bool = False) -> bool:
        rebrung.append(target.bundle_id)
        return True

    monkeypatch.setattr("hc.session.bring_forward.rebring", rebring)
    await go(run, ['launch "Google Chrome"'], [])
    assert seen == ["com.google.Chrome"]
    assert await run.session.focus.after_yes() is True and rebrung == ["com.google.Chrome"]  # M11
