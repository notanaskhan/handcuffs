"""F040 rev 2: the Verb x IntentClass table, sends-off extras and fail-closed cases."""

from typing import Any

import pytest

from hc.core.action import Action, IntentClass, Verb
from hc.core.match import FIELD_CAP
from hc.safety.gate import Outcome
from hc.safety.hard_deny import EXEMPT
from hc.safety.intent import LINE_BREAKS, Classification, TargetInfo
from unit.safety.gate_support import action
from unit.safety.label_support import (
    ALL_ON,
    AREA,
    BUTTON,
    FIELD,
    NAMES,
    POPUP,
    gate,
    gctx,
    keys,
    off,
    pick,
    put,
)
from unit.safety.label_support import stage as run

DENY, ALLOW = Outcome.DENY, Outcome.ALLOW
NEUTRAL = {"e1": TargetInfo(BUTTON, "Open"), "e2": TargetInfo(FIELD, "Title"),
           "e3": TargetInfo(POPUP, "Actions")}  # fmt: skip
SPOOFS = ["‮DNES", "Open⁧", "a" * (FIELD_CAP + 1), "Отправить", "送信"]  # bidi, oversized, scripts


def neutral(verb: Verb) -> Action:
    """Each verb with arguments the stage's own reading finds harmless (the classifier is forced)."""
    if verb is Verb.PUT:
        return action(verb, target="e2", args={"text": "hi"})
    if verb is Verb.KEYS:
        return action(verb, target=None, args={"combo": "down"})
    if verb is Verb.PICK:
        return action(verb, target="e3", args={"item": "Open"})
    if verb is Verb.LAUNCH:
        return action(verb, target=None, args={"app": "Mail"})
    return action(verb, target="e1" if verb is Verb.TAP else None)


def expected(verb: Verb, intent: IntentClass, name: str) -> str | None:
    if verb in EXEMPT:
        return None
    if name == "reads":
        return "label.reads"  # you can't act on what you can't see
    if name == "types":
        return "label.types" if verb is Verb.PUT or intent is IntentClass.TYPE else None
    if name == "sends":
        return "label.sends" if intent is IntentClass.SEND else None
    return "label.spends" if intent is IntentClass.SPEND else None


@pytest.fixture
def force(monkeypatch: pytest.MonkeyPatch) -> Any:
    def set_intent(intent: IntentClass) -> None:
        def fake(cmd: object, resolver: object) -> Classification:
            return Classification(intent, False, ("verb:tap",))

        monkeypatch.setattr("hc.safety.label_stage.classify", fake)

    return set_intent


@pytest.mark.parametrize("verb", list(Verb))
@pytest.mark.parametrize("intent", list(IntentClass))
@pytest.mark.parametrize("name", NAMES)
def test_full_table(force: Any, verb: Verb, intent: IntentClass, name: str) -> None:
    force(intent)
    r = run(neutral(verb), gctx(off(name), **NEUTRAL))
    want = expected(verb, intent, name)
    assert (r.outcome, r.rule_ids) == ((DENY, (want,)) if want else (ALLOW, ()))
    assert run(neutral(verb), gctx(ALL_ON, **NEUTRAL)).outcome is ALLOW


@pytest.mark.parametrize("intent", [IntentClass.DELETE, IntentClass.QUIT, IntentClass.CREDENTIAL])
@pytest.mark.parametrize("name", ["types", "sends", "spends"])
def test_delete_quit_credential_are_always_confirms_not_labels(force: Any, intent: IntentClass,
                                                               name: str) -> None:  # fmt: skip
    force(intent)
    assert run(neutral(Verb.TAP), gctx(off(name), **NEUTRAL)).outcome is ALLOW


@pytest.mark.parametrize("name", NAMES)
def test_classifier_error_fails_closed(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    def boom(cmd: object, resolver: object) -> Classification:
        raise RuntimeError("classifier bug")

    monkeypatch.setattr("hc.safety.label_stage.classify", boom)
    r = run(neutral(Verb.TAP), gctx(off(name), **NEUTRAL))
    assert (r.outcome, r.rule_ids) == (DENY, ("label.reads",) if name == "reads" else ("label.unknown",))
    assert run(neutral(Verb.TAP), gctx(ALL_ON, **NEUTRAL)).outcome is ALLOW


# --- sends off: the extras -------------------------------------------------------------------------------


@pytest.mark.parametrize("brk", sorted(LINE_BREAKS))
def test_put_with_any_line_break_is_a_send(brk: str) -> None:
    r = run(put(f"hi{brk}there"), gctx(off("sends"), e1=TargetInfo(AREA, "Message")))
    assert (r.outcome, r.rule_ids) == (DENY, ("label.sends",))


@pytest.mark.parametrize("combo", ["return", "enter", "cmd+return", "shift+return"])
def test_return_in_a_single_line_field_is_a_send(combo: str) -> None:
    r = run(keys(combo), gctx(off("sends"), focus=TargetInfo(FIELD, "To")))
    assert (r.outcome, r.rule_ids) == (DENY, ("label.sends",))


@pytest.mark.parametrize("label", ["Submit", "SUBMITORDER", "Send now", "Sеnd", "ＳＥＮＤ", "Send⠀Now",
                                   "SENDNOW", "Post", "Reply all", "Resend"])  # fmt: skip
def test_send_words_and_spoofs_deny(label: str) -> None:
    r = run(action(), gctx(off("sends"), e1=TargetInfo(BUTTON, label)))
    assert (r.outcome, r.rule_ids) == (DENY, ("label.sends",))


@pytest.mark.parametrize("label", ["Pay", "PAYMONEY", "Buy now", "Checkout", "Place order", "Pay⠀Now"])
def test_spend_words_deny(label: str) -> None:
    r = run(action(), gctx(off("spends"), e1=TargetInfo(BUTTON, label)))
    assert (r.outcome, r.rule_ids) == (DENY, ("label.spends",))


@pytest.mark.parametrize("item", ["Send", "Submit", "Forward"])
def test_pick_of_a_send_item(item: str) -> None:
    r = run(pick(item), gctx(off("sends"), e1=TargetInfo(POPUP, "Actions")))
    assert (r.outcome, r.rule_ids) == (DENY, ("label.sends",))


def test_space_on_a_send_button_and_put_on_a_button() -> None:
    assert run(keys("space"), gctx(off("sends"), focus=TargetInfo(BUTTON, "Send"))).rule_ids == (
        "label.sends",
    )
    assert run(keys("space"), gctx(off("sends"), focus=TargetInfo(BUTTON, "Open"))).outcome is ALLOW
    assert run(put(" "), gctx(off("sends"), e1=TargetInfo(BUTTON, "Send"))).rule_ids == ("label.sends",)


def test_near_text_names_an_unlabelled_send_button() -> None:
    r = run(action(), gctx(off("sends"), e1=TargetInfo(BUTTON, "Button", near="Send")))
    assert r.rule_ids == ("label.sends",)


# --- fails closed with sends or spends off ---------------------------------------------------------------


class Broken:
    def resolve(self, ref: str) -> Any:
        raise RuntimeError("resolver down")

    def focused(self) -> Any:
        raise RuntimeError("resolver down")


@pytest.mark.parametrize("name", ["sends", "spends"])
@pytest.mark.parametrize(
    ("a", "targets"),
    [
        (action(), {}),  # unresolved target
        (action(target=None), {}),  # no target at all
        (action(), {"e1": TargetInfo(BUTTON, None, near="Settings")}),  # named only in near text
        (action(), {"e1": TargetInfo(BUTTON, "paperplane.fill")}),  # an SF Symbol name
        (pick("Open"), {}),
        (put(" "), {}),
    ],
)
def test_unclassifiable_target_is_unknown(name: str, a: Action, targets: dict[str, TargetInfo]) -> None:
    r = run(a, gctx(off(name), **targets))
    icon = targets.get("e1") is not None and targets["e1"].label == "paperplane.fill"
    # F188 H1: a send icon's symbol name is read as a send, so Sends off denies it as `label.sends`
    want = ("label.sends",) if icon and name == "sends" else ("label.unknown",)
    assert (r.outcome, r.rule_ids) == (DENY, want)


@pytest.mark.parametrize("name", ["sends", "spends"])
@pytest.mark.parametrize("text", SPOOFS)
@pytest.mark.parametrize("where", ["label", "near", "item"])
def test_spoofed_names_are_unknown(name: str, text: str, where: str) -> None:
    if where == "item":
        a, t = pick(text), TargetInfo(POPUP, "Actions")
    else:
        a, t = action(), TargetInfo(BUTTON, text if where == "label" else "Open", near=text if where == "near"
                                    else None)  # fmt: skip
    if where == "near" and text in ("Отправить", "送信"):
        t = TargetInfo(BUTTON, None, near=text)  # near is read only when the label doesn't name the control
    r = run(a, gctx(off(name), e1=t))
    # F188 H1: "Отправить" and "送信" are send words in every language now: Sends off denies `label.sends`
    send = name == "sends" and text in ("Отправить", "送信")
    assert (r.outcome, r.rule_ids) == (DENY, ("label.sends",) if send else ("label.unknown",))


@pytest.mark.parametrize("name", NAMES)
def test_resolver_errors_are_unknown_with_any_label_off(name: str) -> None:
    for a in (action(), keys("a"), put("x")):
        r = run(a, gctx(off(name), resolver=Broken()))
        assert r.outcome is DENY
        assert r.rule_ids == (("label.reads",) if name == "reads" else ("label.types",) if name == "types"
                              and a.verb is not Verb.TAP else ("label.unknown",))  # fmt: skip


@pytest.mark.parametrize("name", ["sends", "spends"])
@pytest.mark.parametrize("combo", ["nonsense", "f5", "ctrl+k", "cmd+shift+k", "cmd+a+b"])
def test_unlisted_shortcuts_are_unknown(name: str, combo: str) -> None:
    r = run(keys(combo), gctx(off(name), focus=TargetInfo("AXGroup", "Mail")))
    assert (r.outcome, r.rule_ids) == (DENY, ("label.unknown",))


def test_return_with_spends_off_is_unknown() -> None:
    r = run(keys("return"), gctx(off("spends"), focus=TargetInfo(BUTTON, "Open")))
    assert (r.outcome, r.rule_ids) == (DENY, ("label.unknown",))


def test_unresolved_target_with_only_types_off_is_allowed() -> None:
    assert run(action(), gctx(off("types"))).outcome is ALLOW


def test_full_gate_keeps_label_deny_first() -> None:
    d = gate(action(), gctx(off("sends"), e1=TargetInfo(BUTTON, "‮DNES")))
    assert (d.outcome, d.rule_ids[0]) == (DENY, "label.unknown")
