"""F045 security review fixes: menu erase, selection extension, check reasons, rules minimums, near."""

from pathlib import Path
from typing import Any

import pytest

from hc.core.action import Verb
from hc.safety.gate import Gate, Outcome, StageResult
from hc.safety.hard_deny import RulesError
from hc.safety.intent import TargetInfo
from hc.safety.risk import (
    MIN_ERASE_MENU_WORDS,
    MIN_SELECT_WORDS,
    REASONS,
    SELECT_ALL_ERASE,
    UNSURE,
    RiskStage,
    default_rules,
    parse_rules,
)
from unit.safety.risk_support import AREA, CALC, MAIL, T1, T2, TEXTEDIT, act, ctx, decide, keys, stage
from unit.safety.stage_support import stages_without_pre_undo

# ADR 0067: these tests exercise the relaxed classes (delete, quit, high-risk apps, select-all-erase) as
# the asking action, so every confirm.toml [asks] switch is on; the shipped policy is test_autonomy_policy.py.
pytestmark = pytest.mark.asks_on


ROOT = Path(__file__).parents[3]
RULES_FILE = ROOT / "brain/hc/safety/rules/risk.toml"
MUST, ALLOW, HEADS_UP = Outcome.CONFIRM_MUST, Outcome.ALLOW, Outcome.CONFIRM_HEADS_UP


def fired(r: Any) -> bool:
    return SELECT_ALL_ERASE in r.rule_ids


# --- 1. menu erase after a select-all -------------------------------------------------------------------


@pytest.mark.parametrize("label", ["Cut", "Paste", "Clear", "Paste and Match Style", "PASTE"])
@pytest.mark.parametrize("verb", [Verb.TAP, Verb.PICK])
def test_select_all_then_an_erasing_menu_item_must_confirm(label: str, verb: Verb) -> None:
    g = Gate(stages_without_pre_undo())
    c = ctx(TEXTEDIT, e1=TargetInfo("AXMenuItem", label), e2=TargetInfo("AXMenuItem", "Select All"))
    assert decide(g, act(verb, target="e1", item=label), c).outcome is ALLOW  # no select-all yet
    decide(g, act(verb, target="e2", item="Select All"), c)
    d = decide(g, act(verb, target="e1", item=label), c)
    assert d.outcome is MUST and fired(d)


def test_keys_select_all_then_menu_cut_must_confirm() -> None:
    g, c = Gate(stages_without_pre_undo()), ctx(TEXTEDIT, e1=TargetInfo("AXMenuItem", "Cut"))
    decide(g, keys("cmd+a"), c)
    d = decide(g, act(Verb.TAP), c)
    assert (d.outcome, d.rule_ids) == (MUST, (SELECT_ALL_ERASE,))


@pytest.mark.parametrize("label", ["Cutlery", "Pasted", "Clearance", "Copy"])
def test_menu_erase_words_match_whole_words_only(label: str) -> None:
    g, c = Gate(stages_without_pre_undo()), ctx(TEXTEDIT, e1=TargetInfo("AXMenuItem", label))
    decide(g, keys("cmd+a"), c)
    assert not fired(decide(g, act(Verb.TAP), c))


# --- 2. selection extension -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "select", ["cmd+shift+up", "shift+left", "shift+down", "cmd+shift+end", "shift+home", "shift+pagedown",
               "alt+shift+right", "Shift+PageUp"]
)  # fmt: skip
@pytest.mark.parametrize("erase", ["delete", "backspace", "cmd+x"])
def test_selection_extension_then_erase_must_confirm(select: str, erase: str) -> None:
    g, c = Gate(stages_without_pre_undo()), ctx(TEXTEDIT)
    assert not fired(decide(g, keys(select), c))  # cmd+shift+end is always-confirm's own confirm
    d = decide(g, keys(erase), c)
    assert d.outcome is MUST and fired(d)


def test_selection_extension_then_put_must_confirm() -> None:
    g, c = Gate(stages_without_pre_undo()), ctx(TEXTEDIT)
    decide(g, keys("cmd+shift+up"), c)
    assert fired(decide(g, act(Verb.PUT, text="x"), c))


@pytest.mark.parametrize("nav", ["left", "up", "cmd+up", "alt+right", "home", "pagedown", "shift+tab"])
def test_plain_navigation_does_not_select(nav: str) -> None:
    g, c = Gate(stages_without_pre_undo()), ctx(TEXTEDIT)
    decide(g, keys(nav), c)
    assert not fired(decide(g, keys("delete"), c))


# --- 3. LOWs --------------------------------------------------------------------------------------------


def test_check_reasons_must_be_the_stages_own() -> None:
    def odd(action: Any, ctx: Any, heuristic: StageResult) -> StageResult:
        return StageResult(MUST, (UNSURE,), ("risk:model",))

    def own(action: Any, ctx: Any, heuristic: StageResult) -> StageResult:
        return StageResult(MUST, (UNSURE,), ("risk:unclassified",))

    a, c = act(Verb.PUT, app=CALC, text="x"), ctx(CALC)
    assert RiskStage(default_rules(), check=odd)(a, c).rule_ids == ("risk.error",)
    r = RiskStage(default_rules(), check=own)(a, c)
    assert (r.outcome, r.rule_ids, r.reasons) == (MUST, (UNSURE,), ("risk:unclassified",))
    assert "risk:unclassified" in REASONS


def _replace(old: str, new: str) -> str:
    text = RULES_FILE.read_text()
    assert old in text, old
    return text.replace(old, new)


def test_rules_minimums() -> None:
    assert frozenset({"select all"}) == MIN_SELECT_WORDS
    assert frozenset({"cut", "paste"}) == MIN_ERASE_MENU_WORDS
    rules = default_rules()
    assert set(rules.erase_menu_words) == {"cut", "paste", "clear", "paste and match style"}
    with pytest.raises(RulesError):
        parse_rules(_replace('select_words = ["select all"]', 'select_words = ["choose everything"]'))
    for word in ('"cut", ', '"paste", '):
        with pytest.raises(RulesError):
            parse_rules(_replace(word, ""))
    for bad in ('"Cut"', '"resend"'):
        with pytest.raises(RulesError):
            parse_rules(_replace('"cut"', bad))


def test_empty_erase_menu_words_are_refused() -> None:
    text = RULES_FILE.read_text()
    start = text.index("\nerase_menu_words = [") + 1
    end = text.index("]", start) + 1
    with pytest.raises(RulesError):
        parse_rules(text[:start] + "erase_menu_words = []" + text[end:])


@pytest.mark.parametrize("placeholder", ["Button", "icon", "x", "star.fill"])
def test_near_is_read_when_the_label_is_a_placeholder(placeholder: str) -> None:
    t = TargetInfo("AXButton", placeholder, near="Archive")
    r = stage()(act(app=MAIL), ctx(MAIL, e1=t))  # F187: a note (was a heads-up)
    assert r.outcome is Outcome.ALLOW and r.reasons == ("note:risk.reversible_change",)
    s, c = stage(), ctx(TEXTEDIT, e1=TargetInfo("AXMenuItem", placeholder, near="Select All"), e2=AREA)
    s(act(Verb.TAP), c)
    assert fired(s(act(Verb.PUT, target="e2", text="x"), c))


# --- evaluator: the no-turn slot and the live-turn slot are separate ---------------------------------------


def test_turn_then_none_then_turn_keeps_the_live_turn() -> None:
    g, c = Gate(stages_without_pre_undo()), ctx(TEXTEDIT)
    decide(g, keys("cmd+a", turn=T1), c)
    decide(g, keys("left", turn=None), c)
    d = decide(g, keys("backspace", turn=T1), c)
    assert (d.outcome, d.rule_ids) == (MUST, (SELECT_ALL_ERASE,))


def test_none_then_turn_then_none_keeps_the_none_slot() -> None:
    g, c = Gate(stages_without_pre_undo()), ctx(TEXTEDIT)
    decide(g, keys("cmd+a", turn=None), c)
    decide(g, keys("left", turn=T1), c)
    decide(g, keys("left", turn=T2), c)  # a new turn replaces only the turn slot
    d = decide(g, keys("backspace", turn=None), c)
    assert (d.outcome, d.rule_ids) == (MUST, (SELECT_ALL_ERASE,))


def test_a_new_turn_still_clears_the_old_turn() -> None:
    g, c = Gate(stages_without_pre_undo()), ctx(TEXTEDIT)
    decide(g, keys("cmd+a", turn=T1), c)
    decide(g, keys("left", turn=None), c)
    assert not fired(decide(g, keys("backspace", turn=T2), c))
    assert not fired(decide(g, keys("backspace", turn=T1), c))
