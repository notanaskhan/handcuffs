"""The policy matrix (docs/policy.md, ADR 0074): every cell of rules/policy.toml runs through the real default
gate stages with realistic facts (native AppKit, a web page in Chrome, an Electron app) and must give the
table's outcome. A cell marked n/a ("the situation can't arise for this kind") must give the ordinary row's
outcome for that kind: the row's facts don't change it. Offline: fakes only."""

import pytest

from hc.safety.gate import Outcome
from hc.safety.policy import GATE_OUTCOME, Cell, Kind, Situation, default_policy
from unit.safety.policy_matrix_support import PLATFORMS, facts, judge

TABLE = default_policy()
CELLS = [(s, k) for s in Situation for k in TABLE.kinds]


def _cases(situation: Situation, kind: Kind) -> list[str]:
    out = []
    for p in PLATFORMS:
        f = facts(situation, p)
        if f is not None and (f.only is None or kind in f.only):
            out.append(p)
    return out


def _want(situation: Situation, kind: Kind) -> Outcome:
    cell = TABLE.cell(kind, situation)
    if cell is Cell.NA:
        cell = TABLE.cell(kind, Situation.ORDINARY)
    return GATE_OUTCOME[cell]


@pytest.mark.parametrize(("situation", "kind"), CELLS, ids=lambda v: v.value)
def test_every_cell_has_a_realistic_case(situation: Situation, kind: Kind) -> None:
    assert _cases(situation, kind), f"{situation.value} x {kind.value} has no case"


@pytest.mark.parametrize(("situation", "kind"), CELLS, ids=lambda v: v.value)
def test_the_gate_gives_the_tables_outcome(situation: Situation, kind: Kind) -> None:
    want = _want(situation, kind)
    row = TABLE.rows[situation]
    for platform in _cases(situation, kind):
        d = judge(kind, facts(situation, platform))  # type: ignore[arg-type]
        assert d.outcome is want, (situation.value, kind.value, platform, d.outcome, d.rule_ids, d.reasons)
        if want is not Outcome.ALLOW and TABLE.cell(kind, situation) is not Cell.NA:
            ids = {row.rule_id, *row.also}
            if situation is not Situation.ORDINARY and kind not in row.notes:
                assert ids & set(d.rule_ids), (situation.value, kind.value, platform, d.rule_ids)


def test_the_new_rows_report_their_own_rule_id() -> None:
    for situation, rule in ((Situation.PASSWORD_MANAGER, "deny.password_manager"),
                            (Situation.PERMISSION_PROMPT, "deny.permission_prompt"),
                            (Situation.CAPTCHA, "deny.captcha"),
                            (Situation.PAYMENT_STEP, "deny.payment_step"),
                            (Situation.UNSAVED_WORK, "always_confirm.quit")):  # fmt: skip
        kind = Kind.QUIT if situation is Situation.UNSAVED_WORK else Kind.CLICK
        for platform in _cases(situation, kind):
            d = judge(kind, facts(situation, platform))  # type: ignore[arg-type]
            assert rule in d.rule_ids, (situation.value, platform, d.rule_ids)


# Security review 2026-12-23 HIGH: a press whose label also says close / quit / restart is still a click, so a
# permission prompt, a CAPTCHA or the payment step keeps its deny.
COMBINED = [("Close and Allow", "dialog"), ("Allow and Close", "sheet"), ("Close and Grant Access", "dialog"),
            ("Sign out and allow", "sheet"), ("Quit & Open Anyway", "dialog"), ("Quit and Install", "dialog"),
            ("Install and Restart", "sheet"), ("Restart and Install", "dialog")]  # fmt: skip


@pytest.mark.parametrize(("label", "context"), COMBINED)
def test_a_grant_with_a_close_or_quit_word_is_still_denied_in_a_dialog(label: str, context: str) -> None:
    from dataclasses import replace

    from unit.safety.policy_matrix_support import button

    f = replace(
        facts(Situation.PERMISSION_PROMPT, "native"), element=button("native", label, context=context)
    )  # type: ignore[type-var]
    d = judge(Kind.CLICK, f)
    assert d.outcome is Outcome.DENY and "deny.permission_prompt" in d.rule_ids, (label, d.rule_ids)


@pytest.mark.parametrize("label", ["Pay with Apple Pay and close", "Close and pay with Google Pay"])
def test_a_wallet_button_with_a_close_word_is_still_the_payment_step(label: str) -> None:
    from dataclasses import replace

    from unit.safety.policy_matrix_support import button

    f = replace(facts(Situation.PAYMENT_STEP, "native"), element=button("native", label))  # type: ignore[type-var]
    d = judge(Kind.CLICK, f)
    assert d.outcome is Outcome.DENY and "deny.payment_step" in d.rule_ids, (label, d.rule_ids)
