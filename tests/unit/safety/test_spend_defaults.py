"""F188 steps 2-4 and 6 (contract D3-D5, Rev 1 item 6): the order guard, the new defaults, labels turned
off keep today's denies, Return with Sends on, and labels only ever widen."""

import ast
import inspect
from dataclasses import replace
from pathlib import Path

import pytest

from hc.agents import CLI_PROFILE
from hc.agents.profile import ProfileLabels
from hc.core.action import Verb
from hc.safety import spend
from hc.safety.gate import Outcome
from hc.safety.stages import AlwaysConfirmStage, default_stages
from unit.safety.smooth_support import AGENT, View, act, all_on, area, button, field, judge, keys, tap

# ADR 0067: these tests exercise the relaxed classes (delete, quit, high-risk apps, select-all-erase) as
# the asking action, so every confirm.toml [asks] switch is on; the shipped policy is test_autonomy_policy.py.
pytestmark = pytest.mark.asks_on


BRAIN = Path(__file__).parents[3] / "brain" / "hc"
MUST, DENY, ALLOW = Outcome.CONFIRM_MUST, Outcome.DENY, Outcome.ALLOW


# --- step 2: the order guard --------------------------------------------------------------------------------


def test_the_order_guard_passes_with_the_real_wiring() -> None:
    spend.order_guard(all_on())  # no raise


def test_the_order_guard_raises_when_money_no_longer_taps(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spend, "check", lambda action, ctx: ())
    with pytest.raises(RuntimeError):
        spend.order_guard(all_on())


def test_the_order_guard_is_quiet_with_spends_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spend, "check", lambda action, ctx: ())
    spend.order_guard(all_on(spends=False))


def test_the_order_guard_reads_no_rules_file(monkeypatch: pytest.MonkeyPatch) -> None:
    from hc.safety import confirm_rules

    def boom() -> None:
        raise AssertionError("order_guard read confirm.toml")

    monkeypatch.setattr(confirm_rules, "default_rules", boom)
    spend.order_guard(all_on())


def _calls(func: object) -> set[str]:
    tree = ast.parse(inspect.cleandoc("\n" + inspect.getsource(func)))  # type: ignore[arg-type]
    found = set()
    for node in ast.walk(tree):
        call = isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        if call and isinstance(node.func.value, ast.Name):  # type: ignore[attr-defined]
            found.add(f"{node.func.value.id}.{node.func.attr}")
    return found


def test_the_always_confirm_stage_calls_spend_check() -> None:
    assert "spend.check" in _calls(AlwaysConfirmStage.__call__)


def test_the_label_stage_reads_money_through_spend() -> None:
    from hc.safety import label_stage

    assert "spend.money_press" in _calls(label_stage._press)


def test_the_session_runs_the_order_guard_at_import() -> None:
    source = (BRAIN / "session" / "session.py").read_text(encoding="utf-8")
    assert "spend.order_guard(CLI_RUN_PROFILE)" in source


def test_the_default_stages_hold_the_always_confirm_stage() -> None:
    assert any(type(s) is AlwaysConfirmStage for s in default_stages())


# --- step 3: defaults; labels off keep today's denies ------------------------------------------------------


def test_the_built_in_profile_has_all_four_on() -> None:
    from hc.session.session import CLI_RUN_PROFILE

    assert CLI_PROFILE.labels == ProfileLabels(reads=True, types=True, sends=True, spends=True)
    flags = (CLI_RUN_PROFILE.reads, CLI_RUN_PROFILE.types, CLI_RUN_PROFILE.sends, CLI_RUN_PROFILE.spends)
    assert flags == (True, True, True, True)


def test_a_profile_file_without_labels_keeps_sends_and_spends_off() -> None:
    """Contract D3 (evaluator agreed): ProfileLabels() stays the F108 proposal."""
    assert ProfileLabels() == ProfileLabels(reads=True, types=True, sends=False, spends=False)


def test_sends_off_denies_return_in_a_chat_field() -> None:
    d = keys("return", field("Message"), labels=all_on(sends=False))
    assert (d.outcome, d.rule_ids[:1]) == (DENY, ("label.sends",))


def test_spends_off_denies_a_money_press() -> None:
    d = tap(button("Continue", value="$4.99"), labels=all_on(spends=False))
    assert (d.outcome, d.rule_ids[:1]) == (DENY, ("label.spends",))


def test_spends_off_denies_an_unreadable_press_as_unknown() -> None:
    d = tap(button("Envoyer"), labels=all_on(spends=False))
    assert (d.outcome, d.rule_ids[:1]) == (DENY, ("label.unknown",))


def test_spends_off_denies_a_named_control_near_a_price() -> None:
    """Rev 1 item 3, lockstep: the label stage reads near text for money on a named control too."""
    d = tap(button("Continue", near="Total $4.99"), labels=all_on(spends=False))
    assert (d.outcome, d.rule_ids[:1]) == (DENY, ("label.spends",))


# --- step 4: Return with Sends on --------------------------------------------------------------------------


def test_return_in_a_plain_field_is_one_send_tap() -> None:
    d = keys("return", field("Message"))
    assert (d.outcome, d.rule_ids) == (MUST, ("always_confirm.send",))
    assert "label.unknown" not in d.rule_ids


def test_return_in_a_consent_modal_is_a_grant_tap() -> None:
    d = keys("return", field("Message", context="sheet"), modal=True)
    assert d.outcome is MUST and "always_confirm.grant" in d.rule_ids


def test_return_in_a_search_field_just_runs() -> None:
    d = keys("return", field("Search", role="AXTextField", subrole="AXSearchField"))
    assert (d.outcome, d.rule_ids) == (ALLOW, ())


# --- step 6: labels only widen ------------------------------------------------------------------------------


ONE_TAPS = {
    "delete": (lambda: act(Verb.TAP), lambda: View(e1=button("Delete"))),
    "pay": (lambda: act(Verb.TAP), lambda: View(e1=button("Buy now"))),
    "priced": (lambda: act(Verb.TAP), lambda: View(e1=button("Continue", value="$4.99"))),
    "newline": (lambda: act(Verb.PUT, text="hi\nthere"), lambda: View(e1=area("Chat"))),
    "return": (lambda: act(Verb.KEYS, None, combo="return"), lambda: View(field("Message"))),
}


@pytest.mark.parametrize("name", list(ONE_TAPS))
def test_default_labels_never_skip_a_one_tap(name: str) -> None:
    """F108's widen-only test over the one-tap rows, with the new built-in labels on the real gate."""
    from hc.session.session import CLI_RUN_PROFILE

    make_action, make_view = ONE_TAPS[name]
    d = judge(make_action(), make_view(), labels=replace(CLI_RUN_PROFILE, agent=AGENT))
    assert d.outcome is MUST, (name, d)


def test_the_new_defaults_drop_the_spends_off_unknown_only_for_readable_presses() -> None:
    """Rev 2 item 4 context: with Spends on, a non-English word outside the lists just runs (with its note),
    the residual ADR 0055 records; with Spends off it stays `label.unknown`. F188 H1: "Envoyer" is a send
    word now (one send tap), so the residual row is "Suivant" (Next)."""
    on = tap(button("Suivant"), ui="fr")
    off = tap(button("Suivant"), ui="fr", labels=all_on(spends=False))
    assert on.outcome is ALLOW and off.rule_ids[:1] == ("label.unknown",)
    sent = tap(button("Envoyer"), ui="fr")
    assert (sent.outcome, sent.rule_ids) == (Outcome.CONFIRM_MUST, ("always_confirm.send",))
