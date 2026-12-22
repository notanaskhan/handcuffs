"""reach-any (ADR 0070; human 2026-12-22: "it should be able to even if the window is not in the front"): an
app that is running but not showing (another Space, full screen, minimized, no window yet) gets the one gated,
disclosed bring-forward per app per task, like off_stage (F053); the client decides the window steps. A
bring-forward for an app with no window that timed out ends with its own line and exit code (app reason
`no_window`)."""

import pytest

from hc.app.progress import Counts
from hc.app.result import classify
from hc.session import run_text as text
from hc.session.refocus import Judged
from hc.session.step_check import PASS, focus_verdict
from unit.session.bf_support import BfLink, body_for, done, run

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("no_lost_tasks")]


@pytest.mark.parametrize("code", ["off_space", "minimized", "fullscreen", "off_stage"])
async def test_each_running_not_showing_code_is_brought_forward_then_goes_on(code: str) -> None:
    link = BfLink([code, "ok"])
    result = await run(link, "tap e1")
    assert result.code == text.EXIT_OK, result.text()
    assert link.types()[:3] == ["observe", "bring_forward", "observe"]
    assert text.bf_line(text.BF_OK, "Notes") in result.text()


async def test_not_running_is_never_brought_forward() -> None:
    link = BfLink(["not_running"], pids=[None])
    result = await run(link, "tap e1")
    assert "bring_forward" not in link.types() and result.code == 4


async def test_no_window_after_the_wait_is_its_own_line() -> None:
    link = BfLink(["off_space"], bring=lambda m: done(m.body.action_id, "timeout"))
    result = await run(link, "tap e1")
    assert result.code == text.EXIT_NO_WINDOW
    assert text.bf_line(text.BF_NO_WINDOW, "Notes") in result.text()
    assert link.types().count("bring_forward") == 1 and "act" not in link.types()


async def test_another_code_that_times_out_keeps_the_timeout_line() -> None:
    link = BfLink(["minimized"], bring=lambda m: done(m.body.action_id, "timeout"))
    result = await run(link, "tap e1")
    assert result.code == 4 and text.bf_line(text.BF_TIMEOUT, "Notes") in result.text()


async def test_once_per_app_per_task() -> None:
    link = BfLink(["off_space", "off_space"])  # still not showing after an ok bring: never a second one
    result = await run(link, "tap e1")
    assert link.types().count("bring_forward") == 1 and result.code == 4


def test_the_post_card_recheck_goes_on_while_still_not_showing() -> None:
    judged = Judged(gen=1, target_fp=None, focused_fp=None)
    for code in ("off_stage", "off_space", "minimized", "fullscreen"):
        body = body_for(code, 5, pid=4242).body
        assert focus_verdict(body, judged, bundle=body.app.bundle_id, pid=4242) == PASS
    gone = body_for("off_space", 5, pid=4243).body  # another process: refused
    assert focus_verdict(gone, judged, bundle=gone.app.bundle_id, pid=4242) != PASS


def test_exit_17_is_no_window() -> None:
    assert text.EXIT_NO_WINDOW == 17
    assert classify("turn", 17, Counts(planned=1), None) == ("failed", "no_window")
