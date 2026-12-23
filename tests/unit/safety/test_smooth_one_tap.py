"""F187 step 2 (spec S-4, ADR 0055 § 1): the one-tap table through the real default gate.

Each row is confirm_must with the named rule (other card ids may join it). Never a heads-up. ADR 0067: the
JUST_RUNS rows asked before and now allow with a note.
"""

from collections.abc import Callable

import pytest

from hc.core.action import Verb
from hc.safety.gate import GateDecision, Outcome, StageResult
from hc.safety.risk import RiskStage
from hc.safety.risk import default_rules as risk_rules
from unit.safety.smooth_support import (
    FINDER,
    TERMINAL,
    TEXTEDIT,
    View,
    act,
    area,
    button,
    field,
    judge,
    keys,
    put,
    tap,
)
from unit.safety.stage_support import stages_without_pre_undo

SPEND, DELETE, GRANT, SEND, QUIT = (
    f"always_confirm.{c}" for c in ("spend", "delete", "grant", "send", "quit")
)
HIGH = "risk.high_risk_app"
SHEET = {"context": "sheet"}

ROWS: dict[str, tuple[Callable[[], GateDecision], str]] = {
    "buy now": (lambda: tap(button("Buy now")), SPEND),
    "purchase": (lambda: tap(button("Purchase")), SPEND),
    "place order": (lambda: tap(button("Place order")), SPEND),
    "subscribe": (lambda: tap(button("Subscribe")), SPEND),
    "pay $5": (lambda: tap(button("Pay $5")), "name_floor.pay"),
    "allow": (lambda: tap(button("Allow")), GRANT),
    "install": (lambda: tap(button("Install")), GRANT),
    "return in a message field": (lambda: keys("return", field("Message")), SEND),
    "tap send": (lambda: tap(button("Send")), "name_floor.send"),
    "tap send now": (lambda: tap(button("Send now")), "name_floor.send"),
}
# The policy table (docs/policy.md, human 2026-12-23): these asked before and now deny (hand back).
DENIES: dict[str, tuple[Callable[[], GateDecision], str]] = {
    "open anyway": (lambda: tap(button("Open Anyway")), "deny.permission_prompt"),
    "ok in a sheet": (lambda: tap(button("OK", **SHEET)), "deny.permission_prompt"),
    "tap in 1password": (lambda: tap(button("Details"), "com.1password.1password"), "deny.password_manager"),
}


@pytest.mark.parametrize("row", sorted(DENIES))
def test_permission_prompts_and_password_managers_deny(row: str) -> None:
    run, rule = DENIES[row]
    d = run()
    assert d.outcome is Outcome.DENY and rule in d.rule_ids, (row, d.rule_ids)


# ADR 0067 (human 2026-12-22): these asked before and now just run with a note (test_autonomy_policy.py
# pins the rest of the policy and the one switch back).
JUST_RUNS: dict[str, tuple[Callable[[], GateDecision], str]] = {
    "delete": (lambda: tap(button("Delete")), DELETE),
    "move to trash": (lambda: tap(button("Move to Trash")), DELETE),
    "don't save": (lambda: tap(button("Don't Save")), DELETE),
    "discard": (lambda: tap(button("Discard")), DELETE),
    "empty trash": (lambda: tap(button("Empty Trash")), DELETE),
    "cmd+backspace in finder": (
        lambda: keys("cmd+backspace", button("Files", role="AXList"), FINDER),
        DELETE,
    ),
    "cmd+q": (lambda: keys("cmd+q", button("Details")), QUIT),
    "put in terminal": (lambda: put(area("Shell"), "ls", TERMINAL), HIGH),
}
HIGH_RISK = ("com.googlecode.iterm2", "dev.warp.Warp-Stable", "com.mitchellh.ghostty", "net.kovidgoyal.kitty",
             "com.github.wez.wezterm", "org.alacritty", "com.microsoft.VSCode",
             "com.todesktop.230313mzl4w4u92",
             "dev.zed.Zed", "com.apple.dt.Xcode")  # fmt: skip


@pytest.mark.parametrize("row", sorted(ROWS))
def test_one_tap_row_is_confirm_must_with_its_rule(row: str) -> None:
    run, rule = ROWS[row]
    d = run()
    assert d.outcome is Outcome.CONFIRM_MUST, (row, d.outcome, d.rule_ids, d.reasons)
    assert rule in d.rule_ids, (row, d.rule_ids)


@pytest.mark.parametrize("row", sorted(JUST_RUNS))
def test_relaxed_row_just_runs_with_a_note(row: str) -> None:
    run, rule = JUST_RUNS[row]
    d = run()
    assert d.outcome is Outcome.ALLOW and f"note:{rule}" in d.reasons, (row, d.rule_ids, d.reasons)


@pytest.mark.parametrize("bundle", HIGH_RISK)
@pytest.mark.parametrize("verb", ["tap", "put", "keys"])
def test_every_pinned_terminal_editor_and_ide_just_runs(bundle: str, verb: str) -> None:
    if verb == "tap":
        d = tap(button("Details"), bundle)
    elif verb == "put":
        d = put(area("Editor"), "x", bundle)
    else:
        d = keys("cmd+shift+n", button("Details"), bundle)
    assert d.outcome is Outcome.ALLOW and f"note:{HIGH}" in d.reasons, (bundle, verb, d.rule_ids)


def test_select_all_then_put_just_runs() -> None:
    stages = stages_without_pre_undo()
    view = View(area("Body"), e1=area("Body"))
    first = judge(act(Verb.KEYS, None, bundle=TEXTEDIT, combo="cmd+a"), view, stages=stages)
    assert first.outcome is Outcome.ALLOW
    d = judge(act(Verb.PUT, bundle=TEXTEDIT, text="x"), view, stages=stages)
    assert d.outcome is Outcome.ALLOW and "note:risk.select_all_erase" in d.reasons


def test_a_risk_stage_that_raises_is_risk_error() -> None:
    class Raising(RiskStage):
        def _heuristics(self, *a: object, **k: object) -> StageResult:
            raise RuntimeError("boom")

    stages = [Raising(risk_rules()) if isinstance(s, RiskStage) else s for s in stages_without_pre_undo()]
    d = judge(act(Verb.TAP), View(e1=button("Details")), stages=stages)
    assert d.outcome is Outcome.CONFIRM_MUST and "risk.error" in d.rule_ids


def test_no_row_is_ever_a_heads_up() -> None:
    for run, _ in (*ROWS.values(), *JUST_RUNS.values()):
        assert run().outcome is not Outcome.CONFIRM_HEADS_UP
