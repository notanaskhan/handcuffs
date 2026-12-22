"""web-act: a UI change while waiting re-plans from a fresh look; it never shows as "Not allowed" or ends the task.

Live case 2026-12-22 (Granola, Electron): "Clicking 'Search'" ✓, "Waiting for Granola" ✓, then "⊘ Not allowed:
look", and the task ended. The `look` after the `wait` was re-checked like an act step; the search panel had
moved the focus, so it was refused (`deny.focus_moved`) and `refused_step` ended the task.
"""

import json
from typing import Any

import pytest

from guardrails.action_path_drivers import YES, Case, rig
from hc.app.progress import BASE_KEYS
from hc.safety.focus_moved import FOCUS_MOVED, RECHECK_FAILED, STALE_TARGET
from hc.session import run_text as text
from hc.session.refusal import REPLAN_RULES
from hc.session.stale_lines import PLAN_STALE
from unit.session.test_refocus_live import Watch, moved, play


def denied(r: Any) -> list[dict[str, Any]]:
    printed: list[str] = r.session.printed
    return [
        rec for rec in (json.loads(x) for x in printed if x.startswith("{")) if rec.get("event") == "denied"
    ]


@pytest.mark.asyncio
async def test_a_look_after_a_wait_is_never_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    r = rig(monkeypatch, Case("wait", (), 0))
    watch = Watch(change=moved)
    watch.install(monkeypatch, r)
    run = await play(r, "wait 1", "look")
    assert denied(r) == [] and "observe" not in watch.order  # no re-check for a look
    assert not any(text.FOCUS_MOVED in line for line in run.err)


@pytest.mark.asyncio
async def test_a_tap_after_a_wait_with_focus_moved_re_plans(monkeypatch: pytest.MonkeyPatch) -> None:
    r = rig(monkeypatch, Case("wait", (), 0))
    watch = Watch(change=moved)
    watch.install(monkeypatch, r)
    run = await play(r, "wait 1", "tap e8")
    rules = [rec["rule_ids"][0] for rec in denied(r)]
    assert rules and rules[0] == FOCUS_MOVED
    assert run.err[0].endswith(text.replanning(1, 1))  # looking again, not an end
    assert all(rec.get("replan") is True for rec in denied(r))
    assert all(frozenset(rec) != BASE_KEYS for rec in denied(r))  # the bar's step list skips them


@pytest.mark.asyncio
async def test_a_card_re_check_that_cant_be_trusted_re_plans(monkeypatch: pytest.MonkeyPatch) -> None:
    r = rig(monkeypatch, Case("yes", ("tap e5",), 0, answers=(YES,)))
    Watch(change=lambda b: None).install(monkeypatch, r)
    run = await play(r, "tap e5")
    assert denied(r)[0]["rule_ids"] == [RECHECK_FAILED]
    assert run.err[0].endswith(text.replanning(1, 1))
    assert not any(text.RECHECK_FAILED in line for line in run.err)


def test_every_re_plan_rule_is_marked() -> None:
    assert frozenset({PLAN_STALE, STALE_TARGET, FOCUS_MOVED, RECHECK_FAILED}) == REPLAN_RULES
