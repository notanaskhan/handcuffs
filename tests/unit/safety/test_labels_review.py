"""F040 security-review fixes: money words, editing menu items, ctrl keys, non-English, control chars."""

import dataclasses

import pytest

from hc.core.action import Verb
from hc.safety.gate import GateContext, Outcome
from hc.safety.intent import TargetInfo
from unit.safety.gate_support import action
from unit.safety.label_support import ALL_ON, AREA, BUTTON, FIELD, POPUP, gctx, keys, off, pick, put
from unit.safety.label_support import stage as run

DENY, ALLOW = Outcome.DENY, Outcome.ALLOW
MONEY_DENY = {("label.spends",), ("label.unknown",)}


def lang(c: GateContext, language: str | None) -> GateContext:
    return dataclasses.replace(c, ui_language=language)


# 1. HIGH: spends off denies buttons that commit money
@pytest.mark.parametrize(
    "label",
    ["$4.99", "€4,99", "Tip $5", "Place bid", "Book now", "Reserve", "Rent", "Upgrade to Pro",
     "Start free trial", "Get", "Install", "1-Click", "Kaufen", "Acheter", "4.99 USD", "USD 5", "£3",
     "Subscribe", "Donate", "Purchase", "Buy", "Order", "Rent movie", "Get 9.99"],
)  # fmt: skip
@pytest.mark.parametrize("how", ["tap", "pick", "space"])
def test_spends_off_denies_money_presses(label: str, how: str) -> None:
    if how == "tap":
        r = run(action(), gctx(off("spends"), e1=TargetInfo(BUTTON, label)))
    elif how == "pick":
        r = run(pick(label), gctx(off("spends"), e1=TargetInfo(POPUP, "Actions")))
    else:
        r = run(keys("space"), gctx(off("spends"), focus=TargetInfo(BUTTON, label)))
    assert r.outcome is DENY
    assert r.rule_ids in MONEY_DENY


@pytest.mark.parametrize("label", ["$4.99", "Place bid", "Book now", "Install", "1-Click"])
def test_money_words_are_named_spends(label: str) -> None:
    r = run(action(), gctx(off("spends"), e1=TargetInfo(BUTTON, label)))
    assert r.rule_ids == ("label.spends",)


@pytest.mark.parametrize("label", ["Open", "Archive", "Version 2", "Page 3 of 10", "Settings"])
def test_plain_presses_still_pass_with_spends_off(label: str) -> None:
    assert run(action(), gctx(off("spends"), e1=TargetInfo(BUTTON, label))).outcome is ALLOW


@pytest.mark.parametrize("label", ["$4.99", "Place bid", "Kaufen"])
def test_money_words_need_spends_off(label: str) -> None:
    assert run(action(), gctx(ALL_ON, e1=TargetInfo(BUTTON, label))).outcome is ALLOW
    assert run(action(), gctx(off("types"), e1=TargetInfo(BUTTON, label))).outcome is ALLOW


# 2. types off: editing menu items
@pytest.mark.parametrize(
    "label",
    ["Paste", "Paste and Match Style", "Cut", "Undo", "Redo", "AutoFill", "Emoji & Symbols", "Delete",
     "Undo Typing", "PASTE"],
)  # fmt: skip
@pytest.mark.parametrize("how", ["tap", "pick"])
def test_types_off_denies_editing_menu_items(label: str, how: str) -> None:
    if how == "tap":
        r = run(action(), gctx(off("types"), e1=TargetInfo("AXMenuItem", label)))
    else:
        r = run(pick(label), gctx(off("types"), e1=TargetInfo(POPUP, "Edit")))
    assert (r.outcome, r.rule_ids) == (DENY, ("label.types",))


@pytest.mark.parametrize("label", ["Copy", "Select All", "Find", "Open"])
def test_types_off_leaves_other_menu_items(label: str) -> None:
    assert run(action(), gctx(off("types"), e1=TargetInfo("AXMenuItem", label))).outcome is ALLOW


# 3. types off: unplaced keys with an editable or unknown focus
@pytest.mark.parametrize("combo", [f"ctrl+{k}" for k in "abdefhknoptvymj"] + ["f5", "nonsense", "cmd+a+b"])
@pytest.mark.parametrize("focus", [TargetInfo(FIELD, "Title"), TargetInfo(AREA, "Body"), None])
def test_types_off_denies_unplaced_keys_while_editing(combo: str, focus: TargetInfo | None) -> None:
    r = run(keys(combo), gctx(off("types"), focus=focus))
    assert (r.outcome, r.rule_ids) == (DENY, ("label.types",))


def test_unplaced_keys_on_a_non_editable_focus_with_types_off() -> None:
    assert run(keys("ctrl+k"), gctx(off("types"), focus=TargetInfo("AXGroup", "Mail"))).outcome is ALLOW


# 4. non-English UI or labels with sends or spends off. F188 H1: a send word in any language is read, so with
# Sends off it denies the specific `label.sends` (still a deny; with Spends off it stays unreadable).
SEND_WORDS = frozenset({"Envoyer", "Enviar", "Antworten", "Absenden"})


def _want(name: str, label: str) -> tuple[str, ...]:
    return ("label.sends",) if name == "sends" and label in SEND_WORDS else ("label.unknown",)


@pytest.mark.parametrize("name", ["sends", "spends"])
@pytest.mark.parametrize("label", ["Envoyer", "Enviar", "Antworten", "Open"])
@pytest.mark.parametrize("language", ["fr", "de", None, ""])
def test_non_english_ui_makes_every_press_unknown(name: str, label: str, language: str | None) -> None:
    c = lang(gctx(off(name), e1=TargetInfo(BUTTON, label), focus=TargetInfo(BUTTON, label)), language)
    for a in (action(), keys("space"), pick("Open")):
        r = run(a, c)
        assert (r.outcome, r.rule_ids) == (DENY, _want(name, label))


@pytest.mark.parametrize("name", ["sends", "spends"])
@pytest.mark.parametrize("label", ["Envoyer", "Enviar", "Antworten", "Supprimer", "Absenden"])
def test_latin_non_english_label_is_unknown_in_an_english_ui(name: str, label: str) -> None:
    r = run(action(), gctx(off(name), e1=TargetInfo(BUTTON, label)))
    assert (r.outcome, r.rule_ids) == (DENY, _want(name, label))


def test_non_english_ui_with_only_types_off_is_unchanged() -> None:
    c = lang(gctx(off("types"), e1=TargetInfo(BUTTON, "Envoyer")), "fr")
    assert run(action(), c).outcome is ALLOW


def test_non_english_ui_does_not_touch_reading_verbs() -> None:
    c = lang(gctx(off("sends")), "fr")
    for verb in (Verb.SCROLL, Verb.FIND, Verb.LOOK):
        assert run(action(verb, target=None), c).outcome is ALLOW


# 5. put text with control or format characters
@pytest.mark.parametrize("ch", ["\t", "\x00", "\x1b", "​", "‮", "⁦", "﻿", "\x7f"])
def test_put_with_control_or_format_chars_is_a_send(ch: str) -> None:
    r = run(put(f"hi{ch}there"), gctx(off("sends"), e1=TargetInfo(FIELD, "Title")))
    assert (r.outcome, r.rule_ids) == (DENY, ("label.sends",))


def test_put_plain_text_with_spaces_is_not_a_send() -> None:
    r = run(put("hi there, café 3.5 – ok"), gctx(off("sends"), e1=TargetInfo(FIELD, "Title")))
    assert r.outcome is ALLOW


# 6. types off: return in a text area or with an unknown focus types a newline
@pytest.mark.parametrize("focus", [TargetInfo(AREA, "Body"), None])
def test_types_off_denies_return_in_a_text_area(focus: TargetInfo | None) -> None:
    r = run(keys("return"), gctx(off("types"), focus=focus))
    assert (r.outcome, r.rule_ids) == (DENY, ("label.types",))


def test_types_off_return_in_a_single_line_field_is_allowed() -> None:
    assert run(keys("return"), gctx(off("types"), focus=TargetInfo(FIELD, "To"))).outcome is ALLOW
