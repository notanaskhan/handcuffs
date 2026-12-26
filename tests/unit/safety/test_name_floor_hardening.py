"""F039 security-review fixes: blank fillers, run-ons, Return, put on a control, bidi controls."""

import asyncio
from typing import Any

import pytest

from hc.core.action import Verb
from hc.core.claims import ClaimRegistry
from hc.safety.gate import Gate, GateContext, Mode, Outcome
from hc.safety.intent import TargetInfo
from hc.safety.name_floor import RUN_ON_SUFFIXES, NameFloorStage
from unit.safety.gate_support import AGENT, APP, Stub, action, all_on, ctx
from unit.safety.stage_support import stages_without_pre_undo

# ADR 0067: these tests exercise the relaxed classes (delete, quit, high-risk apps, select-all-erase) as
# the asking action, so every confirm.toml [asks] switch is on; the shipped policy is test_autonomy_policy.py.
pytestmark = pytest.mark.asks_on


BUTTON = "AXButton"
UNKNOWN = ("name_floor.unknown",)
BLANKS = ["⠀", "ㅤ", "ᅟ", "ﾠ"]


def run(a: Any, c: GateContext) -> tuple[Outcome, tuple[str, ...]]:
    r = NameFloorStage()(a, c)
    return r.outcome, r.rule_ids


def tap(label: str | None, near: str | None = None, role: str | None = BUTTON) -> Any:
    return run(action(), ctx(e1=TargetInfo(role, label, near=near)))


def keys(combo: str, focus: TargetInfo | None) -> Any:
    return run(action(Verb.KEYS, target=None, args={"combo": combo}), ctx(focus=focus))


def put(target: TargetInfo | None, text: str = "hello") -> Any:
    targets = {"e1": target} if target is not None else {}
    return run(action(Verb.PUT, args={"text": text}), ctx(**targets))


# 1. Blank fillers read as a space as well as dropped
@pytest.mark.parametrize("blank", BLANKS)
@pytest.mark.parametrize("where", ["label", "near", "item"])
def test_blank_fillers_dont_hide_words(blank: str, where: str) -> None:
    text = f"Send{blank}Now"
    if where == "label":
        got = tap(text)
    elif where == "near":
        got = tap(None, near=text)
    else:
        got = run(action(Verb.PICK, args={"item": text}), ctx(e1=TargetInfo("AXPopUpButton", "Actions")))
    assert got == (Outcome.CONFIRM_MUST, ("name_floor.send",))


@pytest.mark.parametrize("blank", BLANKS)
def test_blank_inside_a_word_still_reads_as_dropped(blank: str) -> None:
    assert tap(f"Se{blank}nd") == (Outcome.CONFIRM_MUST, ("name_floor.send",))


# 2. Run-ons: a floor word followed by a listed suffix
@pytest.mark.parametrize(
    ("label", "word"),
    [("SENDNOW", "send"), ("sendnow", "send"), ("SUBMITORDER", "submit"), ("deleteall", "delete"),
     ("PAYMONEY", "pay"), ("sendmessages", "send"), ("submitform", "submit"), ("deleteitems", "delete"),
     ("sendit", "send"), ("SendNOW", "send")],
)  # fmt: skip
def test_run_ons_trigger(label: str, word: str) -> None:
    assert tap(label) == (Outcome.CONFIRM_MUST, (f"name_floor.{word}",))


@pytest.mark.parametrize(
    "label",
    ["Sender", "Paywall", "Submitted", "Deleted", "SENDER", "Payload", "Sendable", "Payee",
     "Payment request", "Checkout"],  # payment, purchase, checkout: the classifier's (S-4)
)  # fmt: skip
def test_run_on_rule_keeps_word_starts_out(label: str) -> None:
    assert tap(label) == (Outcome.ALLOW, ())


def test_suffix_list_is_fixed() -> None:
    assert frozenset({"now", "all", "message", "messages", "order", "orders", "it", "form", "payment",
                      "request", "email", "mail", "item", "items", "file", "files", "account",
                      "money"}) == RUN_ON_SUFFIXES  # fmt: skip


# 3. Return presses the default button wherever focus is
@pytest.mark.parametrize("combo", ["return", "enter", "cmd+return", "shift+return"])
def test_return_on_a_plain_control_is_unknown(combo: str) -> None:
    assert keys(combo, TargetInfo(BUTTON, "Open")) == (Outcome.CONFIRM_MUST, UNKNOWN)
    assert keys(combo, TargetInfo("AXGroup", None)) == (Outcome.CONFIRM_MUST, UNKNOWN)


def test_return_on_a_send_control_is_send() -> None:
    assert keys("return", TargetInfo(BUTTON, "Send")) == (Outcome.CONFIRM_MUST, ("name_floor.send",))


def test_return_with_no_focus_is_unknown() -> None:
    assert keys("return", None) == (Outcome.CONFIRM_MUST, UNKNOWN)


def test_return_in_a_text_field_is_left_to_always_confirm() -> None:
    assert keys("return", TargetInfo("AXTextField", "Message")) == (Outcome.ALLOW, ())


def test_space_stays_focus_based() -> None:
    assert keys("space", TargetInfo(BUTTON, "Open")) == (Outcome.ALLOW, ())


# 4. put on a control that isn't a text field
def test_put_into_a_text_field_allows() -> None:
    assert put(TargetInfo("AXTextField", "Send to")) == (Outcome.ALLOW, ())


@pytest.mark.parametrize("role", [BUTTON, None, "AXGroup"])
def test_put_on_a_non_editable_target_is_checked(role: str | None) -> None:
    assert put(TargetInfo(role, "Send"), " ") == (Outcome.CONFIRM_MUST, ("name_floor.send",))
    assert put(TargetInfo(role, "Button", near="Delete")) == (Outcome.CONFIRM_MUST, ("name_floor.delete",))
    assert put(TargetInfo(role, "Open")) == (Outcome.ALLOW, ())


def test_put_on_an_unresolvable_target_is_unknown() -> None:
    assert put(None) == (Outcome.CONFIRM_MUST, UNKNOWN)
    assert run(action(Verb.PUT, target=None, args={"text": "x"}), ctx()) == (Outcome.CONFIRM_MUST, UNKNOWN)


def test_put_space_on_send_button_through_the_gate() -> None:
    reg = ClaimRegistry()
    reg.claim(AGENT, APP)
    c = GateContext(resolver=Stub(None, e1=TargetInfo(BUTTON, "Send")), mode=Mode.LIVE, ui_language="en",
                    allowed_apps=(APP,), claims=reg, labels=all_on())  # fmt: skip
    d = asyncio.run(Gate(stages_without_pre_undo()).decide(action(Verb.PUT, args={"text": " "}), c))
    assert d.outcome is Outcome.CONFIRM_MUST
    assert "name_floor.send" in d.rule_ids


# 5. Bidi controls can reorder what the user sees
@pytest.mark.parametrize("bidi", ["\u202b", "\u202e", "\u2067", "\u2068"])
def test_bidi_controls_are_unknown(bidi: str) -> None:
    assert tap(f"{bidi}DNES") == (Outcome.CONFIRM_MUST, UNKNOWN)
    assert tap("Open", near=f"x{bidi}") == (Outcome.CONFIRM_MUST, UNKNOWN)
    pick = action(Verb.PICK, args={"item": f"{bidi}DNES"})
    assert run(pick, ctx(e1=TargetInfo("AXPopUpButton", "Actions"))) == (Outcome.CONFIRM_MUST, UNKNOWN)


# 2026-12-25: left-to-right marks can't reverse a word (a mail app's "Send <LRE>(Cmd+Enter)<PDF>")
@pytest.mark.parametrize("ltr", ["\u202a", "\u202c", "\u202d", "\u2066", "\u2069"])
def test_left_to_right_marks_are_read_as_text(ltr: str) -> None:
    assert tap(f"Send {ltr}(\u2318Enter){ltr}")[0] is Outcome.CONFIRM_MUST  # still the send word
    assert tap(f"Send {ltr}(\u2318Enter){ltr}")[1] != UNKNOWN
    assert tap(f"{ltr}Open{ltr}") == (Outcome.ALLOW, ())


# fix-actions (launch test 2026-12-26): typing a draft into a chat field named with a localized format string
# (macOS wraps every substituted name or number in FSI ... PDI) asked "name_floor.unknown" and timed out.
@pytest.mark.parametrize("role", ["AXTextArea", "AXTextField"])
@pytest.mark.parametrize("isolate", ["⁦", "⁧", "⁨"])
def test_typing_into_a_field_named_with_isolates_just_runs(role: str, isolate: str) -> None:
    named = f"Message {isolate}+91 72083 53261⁩"
    assert put(TargetInfo(role, named)) == (Outcome.ALLOW, ())
    assert put(TargetInfo(role, None, near=f"Chat with {isolate}Sam⁩")) == (Outcome.ALLOW, ())


@pytest.mark.parametrize("override", ["‫", "‮"])
def test_typing_into_a_field_named_with_an_override_still_asks(override: str) -> None:
    assert put(TargetInfo("AXTextArea", f"Message {override}maS")) == (Outcome.CONFIRM_MUST, UNKNOWN)


def test_pressing_a_control_named_with_isolates_still_asks() -> None:
    assert tap("Call ⁨Sam⁩") == (Outcome.CONFIRM_MUST, UNKNOWN)
