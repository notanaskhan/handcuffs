"""F039: name floor stage, called directly (docs/sprints/F039.md, rev 2)."""

import ast
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import hc.safety.intent as intent_mod
from hc.core.action import Verb
from hc.core.match import FIELD_CAP
from hc.safety import name_floor
from hc.safety.gate import REASON, RULE_ID, GateContext, Mode, Outcome
from hc.safety.intent import TargetInfo
from hc.safety.name_floor import EXEMPT, NAME_FLOOR_RULES, NameFloorStage
from unit.safety.gate_support import Stub, action, ctx
from unit.safety.support import Broken

# ADR 0067: these tests exercise the relaxed classes (delete, quit, high-risk apps, select-all-erase) as
# the asking action, so every confirm.toml [asks] switch is on; the shipped policy is test_autonomy_policy.py.
pytestmark = pytest.mark.asks_on


BUTTON = "AXButton"
UNKNOWN = ("name_floor.unknown",)
OVERSIZED = ("name_floor.oversized",)


def floor(label: str | None = None, near: str | None = None, role: str | None = BUTTON) -> Any:
    r = NameFloorStage()(action(), ctx(e1=TargetInfo(role, label, near=near)))
    return r.outcome, r.rule_ids


def tap_ids(label: str) -> tuple[str, ...]:
    return floor(label)[1]  # type: ignore[no-any-return]


def bare(resolver: Any) -> GateContext:
    return GateContext(resolver=resolver, mode=Mode.LIVE, ui_language="en")


def keys(combo: str, focus: TargetInfo | None, resolver: Any = None) -> Any:
    c = ctx(focus=focus) if resolver is None else bare(resolver)
    r = NameFloorStage()(action(Verb.KEYS, target=None, args={"combo": combo}), c)
    return r.outcome, r.rule_ids


def test_rules_are_pinned() -> None:
    words = ("send", "delete", "pay", "submit", "unknown", "oversized")
    assert frozenset(f"name_floor.{w}" for w in words) == NAME_FLOOR_RULES
    assert all(RULE_ID.fullmatch(r) for r in NAME_FLOOR_RULES)
    assert NameFloorStage.name == "name_floor"


@pytest.mark.parametrize(
    ("label", "word"),
    [
        ("Send now", "send"), ("Send", "send"), ("Delete…", "delete"), ("Pay $5", "pay"),
        ("SUBMIT", "submit"), ("send-message", "send"), ("Sеnd", "send"),  # Cyrillic small ie
        ("Se‍nd", "send"), ("ＳＥＮＤ", "send"), ("Se nd", "send"),
        ("Resend", "send"), ("Re-send", "send"), ("Godsend", "send"), ("Prepay", "pay"),
        ("Undelete", "delete"), ("Resubmit", "submit"),
        ("SendNow", "send"), ("DeleteAll", "delete"), ("PayNow", "pay"), ("Send2", "send"),
        ("SеndNow", "send"), ("PayPal", "pay"),  # over-matching PayPal is accepted
    ],
)  # fmt: skip
def test_floor_words_and_variants_trigger(label: str, word: str) -> None:
    assert floor(label) == (Outcome.CONFIRM_MUST, (f"name_floor.{word}",))


@pytest.mark.parametrize(
    "label",
    ["Sender", "Paywall settings", "Submitted items", "Deleted Items", "Open", "Payment", "Display",
     "Spend", "Legend", "Senders", "Paywalls", "Deletes"],
)  # fmt: skip
def test_word_starts_and_other_words_do_not_trigger(label: str) -> None:
    assert floor(label) == (Outcome.ALLOW, ())


def test_several_words_each_get_an_id() -> None:
    assert tap_ids("Send and delete") == ("name_floor.send", "name_floor.delete")


@pytest.mark.parametrize("label", [None, "", "   ", "Button", "icon", "paperplane.fill", "x", "→"])
def test_missing_or_placeholder_label_uses_near(label: str | None) -> None:
    assert floor(label, near="Send") == (Outcome.CONFIRM_MUST, ("name_floor.send",))


def test_near_is_ignored_when_the_label_names_the_control() -> None:
    assert floor("Open", near="Send") == (Outcome.ALLOW, ())


def test_unlabelled_without_floor_words_allows() -> None:
    assert floor(None, near="Settings") == (Outcome.ALLOW, ())


def test_pick_item_triggers() -> None:
    a = action(Verb.PICK, args={"item": "Delete"})
    r = NameFloorStage()(a, ctx(e1=TargetInfo("AXPopUpButton", "Actions")))
    assert (r.outcome, r.rule_ids) == (Outcome.CONFIRM_MUST, ("name_floor.delete",))


def test_pick_oversized_item() -> None:
    a = action(Verb.PICK, args={"item": "a" * (FIELD_CAP + 1)})
    assert NameFloorStage()(a, ctx(e1=TargetInfo("AXPopUpButton", "Actions"))).rule_ids == OVERSIZED


@pytest.mark.parametrize("field", ["label", "near"])
def test_oversized_label_or_near(field: str) -> None:
    big = "a" * (FIELD_CAP + 1)
    t = TargetInfo(BUTTON, big if field == "label" else "Open", near=big if field == "near" else None)
    assert NameFloorStage()(action(), ctx(e1=t)).rule_ids == OVERSIZED


@pytest.mark.parametrize("combo", ["space", "return", "enter", "cmd+return", "shift+space", "Return"])
def test_pressing_keys_on_a_focused_floor_button(combo: str) -> None:
    assert keys(combo, TargetInfo(BUTTON, "Pay")) == (Outcome.CONFIRM_MUST, ("name_floor.pay",))
    assert keys(combo, TargetInfo(BUTTON, "Send"))[1] == ("name_floor.send",)


@pytest.mark.parametrize("combo", ["a", "tab", "cmd+c", "down", "cmd", "escape"])
def test_other_keys_allow(combo: str) -> None:
    assert keys(combo, TargetInfo(BUTTON, "Send")) == (Outcome.ALLOW, ())


@pytest.mark.parametrize("combo", ["", "nonsense", "cmd+wat", "space+bogus"])
def test_unparseable_combo_is_unknown(combo: str) -> None:
    assert keys(combo, TargetInfo(BUTTON, "Open")) == (Outcome.CONFIRM_MUST, UNKNOWN)


def test_non_string_combo_is_unknown() -> None:
    a = action(Verb.KEYS, target=None, args={"combo": 5})
    r = NameFloorStage()(a, ctx(focus=TargetInfo(BUTTON, "Open")))
    assert r.rule_ids == UNKNOWN


def test_press_in_an_editable_field_is_skipped() -> None:
    assert keys("space", TargetInfo("AXTextField", "Send")) == (Outcome.ALLOW, ())
    assert keys("return", TargetInfo("AXTextArea", "Delete")) == (Outcome.ALLOW, ())


@pytest.mark.parametrize("role", [None, "AXGroup", "AXSecureTextField", "AXStaticText"])
def test_any_other_role_is_checked(role: str | None) -> None:
    assert keys("space", TargetInfo(role, "Submit")) == (Outcome.CONFIRM_MUST, ("name_floor.submit",))


def test_press_with_no_focus_is_unknown() -> None:
    assert keys("space", None) == (Outcome.CONFIRM_MUST, UNKNOWN)


class NoFocus:
    def resolve(self, ref: str) -> TargetInfo | None:
        return TargetInfo(BUTTON, "Open")


@pytest.mark.parametrize("resolver", [Broken("raise"), Broken("malformed"), NoFocus()])
def test_press_with_unresolvable_focus_is_unknown(resolver: Any) -> None:
    assert keys("return", None, resolver) == (Outcome.CONFIRM_MUST, UNKNOWN)


@pytest.mark.parametrize("resolver", [Broken("raise"), Broken("malformed"), Stub()])
def test_target_failures_are_unknown(resolver: Any) -> None:
    c = bare(resolver)
    for verb in (Verb.TAP, Verb.PICK):
        r = NameFloorStage()(action(verb, args={"item": "Open"} if verb is Verb.PICK else {}), c)
        assert (r.outcome, r.rule_ids) == (Outcome.CONFIRM_MUST, UNKNOWN)


def test_malformed_target_info_is_unknown() -> None:
    bad = TargetInfo(BUTTON, 5)  # type: ignore[arg-type]
    assert NameFloorStage()(action(), ctx(e1=bad)).rule_ids == UNKNOWN


def test_tap_without_target_is_unknown() -> None:
    assert NameFloorStage()(action(target=None), ctx(e1=TargetInfo(BUTTON, "Open"))).rule_ids == UNKNOWN


def test_every_verb_is_exempt_or_floor_checked() -> None:
    exempt = {
        "say",
        "ask",
        "done",
        "fail",
        "wait",
        "scroll",
        "find",
        "look",
        "launch",
        "bring_forward",
        "file",
        "integration",
    }
    assert frozenset(exempt) == EXEMPT
    send = TargetInfo(BUTTON, "Send")
    for verb in Verb:
        args: dict[str, str | int] = {"combo": "return", "item": "Send", "text": " "}
        if verb in EXEMPT:  # no resolver call at all: a broken one still allows
            r = NameFloorStage()(action(verb, args=args), bare(Broken("raise")))
            assert (r.outcome, r.rule_ids) == (Outcome.ALLOW, ()), verb
        else:
            r = NameFloorStage()(action(verb, args=args), ctx(focus=send, e1=send))
            assert r.rule_ids == ("name_floor.send",), verb


def test_a_future_verb_is_floor_checked() -> None:
    future = SimpleNamespace(verb="press", target="e1", args={})
    r = NameFloorStage()(future, ctx(e1=TargetInfo(BUTTON, "Delete")))  # type: ignore[arg-type]
    assert r.rule_ids == ("name_floor.delete",)
    gone = SimpleNamespace(verb="press", target="e1", args={})
    assert NameFloorStage()(gone, ctx()).rule_ids == UNKNOWN  # type: ignore[arg-type]


def test_floor_works_with_classify_broken(monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(*a: object) -> None:
        raise AssertionError("the floor must not call the classifier")

    monkeypatch.setattr(intent_mod, "classify", explode)
    monkeypatch.setattr("hc.safety.stages.classify", explode)
    r = NameFloorStage()(action(), ctx(e1=TargetInfo(BUTTON, "Send now")))
    assert (r.outcome, r.rule_ids) == (Outcome.CONFIRM_MUST, ("name_floor.send",))


def test_module_does_not_import_classify() -> None:
    assert not hasattr(name_floor, "classify")
    tree = ast.parse(Path(name_floor.__file__).read_text(encoding="utf-8"))
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom | ast.Import)
        for alias in node.names
    }
    assert "classify" not in imported
    assert "hc.safety.stages" not in {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}


def test_ids_and_reasons_never_carry_label_text() -> None:
    for t in (TargetInfo(BUTTON, "Send to Bob"), TargetInfo(BUTTON, None, near="Send to Bob")):
        r = NameFloorStage()(action(), ctx(e1=t))
        assert r.rule_ids == ("name_floor.send",)
        assert all(RULE_ID.fullmatch(x) for x in r.rule_ids)
        assert all(REASON.fullmatch(x) for x in r.reasons)
        assert not any("bob" in x for x in r.rule_ids + r.reasons)


def test_is_named_is_public_and_shared() -> None:
    assert intent_mod.is_named(TargetInfo(BUTTON, "Open"))
    assert not intent_mod.is_named(TargetInfo(BUTTON, "Button"))
    assert not intent_mod.is_named(TargetInfo(BUTTON, "paperplane.fill"))
    assert name_floor.is_named is intent_mod.is_named
