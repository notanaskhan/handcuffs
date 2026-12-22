"""F187 steps 3 and 4 (security review H1, M1, M2/M6; spec S-3, S-4).

Unreadable facts are one tap under every profile (or a stricter deny), never allow. Unplaced keys are a
delete tap; unparseable keys are never. In a modal, an unreadable or unnamed control is a grant in every UI
language, and the grant lists are their own.
"""

import ast
from collections.abc import Callable
from pathlib import Path

import pytest

from hc.core.action import Verb
from hc.safety.gate import GateDecision, Outcome
from hc.safety.labels import Labels
from unit.safety.smooth_support import AGENT, View, act, all_on, button, field, judge, keys, put, tap

# ADR 0067: these tests exercise the relaxed classes (delete, quit, high-risk apps, select-all-erase) as
# the asking action, so every confirm.toml [asks] switch is on; the shipped policy is test_autonomy_policy.py.
pytestmark = pytest.mark.asks_on


RLO = "‮"
BIG = "x" * 5000
FLOOR = ("name_floor.unknown", "name_floor.oversized")
OFF = Labels(agent=AGENT, reads=True, types=True, sends=False, spends=False)
SAFETY = Path(__file__).parents[3] / "brain" / "hc" / "safety"

UNREADABLE: dict[str, Callable[[Labels], GateDecision]] = {
    "unresolved target": lambda lab: tap(None, labels=lab),
    "missing focus for return": lambda lab: keys("return", None, labels=lab),
    "missing focus for space": lambda lab: keys("space", None, labels=lab),
    "resolver error": lambda lab: judge(act(Verb.TAP), View(error=True), labels=lab),
    "bidi in label": lambda lab: tap(button(f"{RLO}dneS"), labels=lab),
    "bidi in value": lambda lab: tap(button("Continue", value=f"{RLO}99.4$"), labels=lab),
    "bidi in near": lambda lab: tap(button(None, near=f"{RLO}eteleD"), labels=lab),
    "bidi in item": lambda lab: judge(
        act(Verb.PICK, item=f"{RLO}dneS"), View(e1=button("Menu", role="AXPopUpButton")), labels=lab
    ),
    "oversized label": lambda lab: tap(button(BIG), labels=lab),
    "oversized value": lambda lab: tap(button("Continue", value=BIG), labels=lab),
    "oversized field label for put": lambda lab: put(field(BIG), "hi", labels=lab),
    "bidi in field label for put": lambda lab: put(field(f"{RLO}eltiT"), "hi", labels=lab),
}


@pytest.mark.parametrize("row", sorted(UNREADABLE))
def test_unreadable_facts_tap_with_labels_all_on(row: str) -> None:
    d = UNREADABLE[row](all_on())
    assert d.outcome in (Outcome.CONFIRM_MUST, Outcome.DENY), (row, d.outcome, d.rule_ids)
    if d.outcome is Outcome.CONFIRM_MUST:
        assert set(d.rule_ids) & {*FLOOR, "always_confirm.grant"}, (row, d.rule_ids)


@pytest.mark.parametrize("row", sorted(UNREADABLE))
def test_unreadable_facts_never_allow_with_sends_and_spends_off(row: str) -> None:
    d = UNREADABLE[row](OFF)
    assert d.outcome in (Outcome.CONFIRM_MUST, Outcome.DENY), (row, d.outcome, d.rule_ids)


def test_labels_off_keeps_label_unknown_for_an_unreadable_press() -> None:
    d = tap(button(None, near="Pay"), labels=OFF)
    assert d.outcome is Outcome.DENY and set(d.rule_ids) & {"label.spends", "label.unknown"}, d.rule_ids


@pytest.mark.parametrize("combo,focus", [("f5", button("Details")), ("j", button("Details")),
                                         ("ctrl+alt+k", button("Details"))])  # fmt: skip
def test_unplaced_keys_are_a_delete_tap(combo: str, focus: object) -> None:
    d = keys(combo, focus)  # type: ignore[arg-type]
    assert d.outcome is Outcome.CONFIRM_MUST, (combo, d.rule_ids)
    assert "always_confirm.delete" in d.rule_ids and "keys:unplaced" in d.reasons


@pytest.mark.parametrize("combo", ["cmd+blorp", "cmd+a+b", "k" * 201])
def test_unparseable_keys_are_never(combo: str) -> None:
    d = keys(combo, field("Title"))
    assert d.outcome is Outcome.DENY and d.rule_ids[0] == "deny.unparseable_keys", d.rule_ids


def test_icon_only_button_in_a_sheet_is_a_grant() -> None:
    d = tap(button(None, context="sheet"))
    assert d.outcome is Outcome.CONFIRM_MUST and "always_confirm.grant" in d.rule_ids


@pytest.mark.parametrize("ui", ["de", "en", None])
def test_loschen_in_a_sheet_is_a_grant_in_every_language(ui: str | None) -> None:
    d = tap(button("Löschen", context="sheet"), ui=ui)
    assert d.outcome is Outcome.CONFIRM_MUST and "always_confirm.grant" in d.rule_ids
    assert "grant:unreadable" in d.reasons


def test_loschen_outside_a_modal_just_runs() -> None:
    d = tap(button("Löschen"), ui="de")
    assert d.outcome is Outcome.ALLOW, d.rule_ids


def test_grant_lists_are_not_shared_with_the_english_word_lists() -> None:
    """The grant module defines its own word sets and imports none of the other modules' word lists."""
    tree = ast.parse((SAFETY / "grant.py").read_text(encoding="utf-8"))
    defined = {t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) for t in n.targets
               if isinstance(t, ast.Name)}  # fmt: skip
    assert {"GRANT_WORDS", "CONTEXT_WORDS"} <= defined
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
    assert not imported & {"TAP_STEMS", "FLOOR_WORDS", "UI_WORDS", "EDITING_WORDS", "MONEY_WORDS"}
    for other in ("intent.py", "label_words.py", "name_floor.py", "stages.py"):
        text = (SAFETY / other).read_text(encoding="utf-8")
        assert "GRANT_WORDS" not in text and "CONTEXT_WORDS" not in text, other
