"""F137 test step 1: presses on consent and execute controls confirm with always_confirm.grant.

Every row runs the AlwaysConfirmStage alone and the real Gate (minus F062's temporary pre-undo stage) with all
labels on in Live.
"""

import pytest

from hc.core.action import Verb
from hc.safety.gate import REASON, Outcome
from hc.safety.grant import CONTEXT_WORDS, GRANT_WORDS, check
from unit.safety.grant_support import (
    GRANT,
    MODAL,
    Resolver,
    act,
    button,
    gate,
    grant_held,
    keys,
    pick,
    put,
    stage,
    tap,
)

FREE = sorted(GRANT_WORDS)
CONTEXT = sorted(CONTEXT_WORDS)


def _must(a: object, r: Resolver) -> tuple[str, ...]:
    """Asks (always_confirm.grant), or since the policy table (2026-12-23) a permission prompt's deny."""
    out, rules, reasons = stage(a, r)  # type: ignore[arg-type]
    assert grant_held(out, rules, reasons), (out, rules, reasons)
    d = gate(a, r)  # type: ignore[arg-type]
    assert grant_held(d.outcome, d.rule_ids, d.reasons), (d.outcome, d.rule_ids)
    assert all(REASON.fullmatch(x) for x in reasons)
    return reasons


def _no_grant(a: object, r: Resolver) -> None:
    _, rules, _ = stage(a, r)  # type: ignore[arg-type]
    assert GRANT not in rules, rules
    assert GRANT not in gate(a, r).rule_ids  # type: ignore[arg-type]


@pytest.mark.parametrize("word", FREE)
def test_every_context_free_word_confirms_as_a_tap_label(word: str) -> None:
    reasons = _must(tap(), Resolver(e1=button(word.title())))
    assert f"grant:word:{word.replace(' ', '_')}" in reasons and "grant:field:label" in reasons


@pytest.mark.parametrize("word", FREE)
def test_every_context_free_word_confirms_as_a_picked_item(word: str) -> None:
    reasons = _must(pick(word.title()), Resolver(e1=button("Permission", role="AXPopUpButton")))
    assert "grant:field:item" in reasons


@pytest.mark.parametrize("word", FREE)
def test_every_context_free_word_confirms_on_space_and_return_and_put_as_press(word: str) -> None:
    focus = button(word.title())
    for combo, reason in (("space", "grant:keys:space"), ("return", "grant:keys:return")):
        reasons = _must(keys(combo), Resolver(focus=focus))
        assert reason in reasons and "grant:field:focus" in reasons
    _must(put(" "), Resolver(e1=focus))


@pytest.mark.parametrize("word", CONTEXT)
@pytest.mark.parametrize("context", [*MODAL, "consent"])
def test_context_words_confirm_in_a_real_dialog(word: str, context: str) -> None:
    reasons = _must(tap(), Resolver(e1=button(word.title(), context=context)))
    assert f"grant:context:{context}" in reasons


@pytest.mark.parametrize("word", CONTEXT)
@pytest.mark.parametrize("context", [None, "weird", "NONE", " none", ""])
def test_an_unknown_context_is_a_normal_window(word: str, context: str | None) -> None:
    """music-fixes (human 2026-12-22): structure, not vocabulary. Only a sheet, dialog, popover or consent
    page is a real dialog; an unknown context is a normal window, where context words just click."""
    _no_grant(tap(), Resolver(e1=button(word.title(), context=context)))


@pytest.mark.parametrize("word", CONTEXT)
def test_context_words_outside_any_context_do_not_grant(word: str) -> None:
    _no_grant(tap(), Resolver(e1=button(word.title())))
    _no_grant(pick(word.title()), Resolver(e1=button("Where", role="AXPopUpButton")))


@pytest.mark.parametrize("context", MODAL)
def test_a_picked_context_word_in_a_modal_popup_confirms(context: str) -> None:
    _must(pick("Open"), Resolver(e1=button("Action", role="AXPopUpButton", context=context)))


# --- return -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("focus", [None, button("Name", role="AXTextField")])
def test_return_with_unknown_or_standard_focus_grants_only_when_the_view_is_modal(focus: object) -> None:
    modal = Resolver(focus=focus, view=True)  # type: ignore[arg-type]
    _, rules, reasons = stage(keys("return"), modal)
    assert GRANT in rules and "grant:keys:return" in reasons
    d = gate(keys("return"), modal)
    assert GRANT in d.rule_ids and d.outcome in (
        Outcome.CONFIRM_MUST,
        Outcome.DENY,
    )  # unknown focus: hard-deny
    _no_grant(keys("return"), Resolver(focus=focus, view=False))  # type: ignore[arg-type]


@pytest.mark.parametrize("context", [*MODAL, "consent"])
def test_return_with_focus_in_a_modal_or_consent_context_grants(context: str | None) -> None:
    field = button("Name", role="AXTextField", context=context)
    assert "grant:keys:return" in _must(keys("return"), Resolver(focus=field, view=False))


def test_return_on_a_focused_grant_button_in_a_standard_window_grants() -> None:
    _must(keys("cmd+return"), Resolver(focus=button("Allow"), view=False))


class _NoView:
    def resolve(self, ref: str) -> None:
        return None

    def focused(self) -> None:
        return None


class _BadView(_NoView):
    def __init__(self, answer: object) -> None:
        self.answer = answer

    def grant_view(self) -> object:
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.mark.parametrize("resolver", [_NoView(), _BadView(RuntimeError("x")), _BadView(1), _BadView(None)])
def test_a_resolver_without_a_good_view_answer_counts_as_modal(resolver: object) -> None:
    assert "grant:keys:return" in check(keys("return"), resolver)


def test_space_on_an_editable_focus_is_typing_not_a_grant() -> None:
    _no_grant(keys("space"), Resolver(focus=button("Allow", role="AXTextField", context="sheet")))


# --- put -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("context", [*MODAL, "consent"])
def test_put_with_a_line_break_in_a_modal_or_consent_context_grants(context: str | None) -> None:
    field = button("Name", role="AXTextField", context=context)
    assert "grant:put:newline" in _must(put("a\nb"), Resolver(e1=field))


def test_put_into_a_field_without_a_break_or_in_a_standard_window_is_not_a_grant() -> None:
    _no_grant(put("a\nb"), Resolver(e1=button("Name", role="AXTextField")))
    _no_grant(put("ab"), Resolver(e1=button("Allow", role="AXTextField", context="sheet")))


def test_put_into_an_unresolvable_target_adds_no_grant() -> None:
    assert check(put(" ", ref="e9"), Resolver()) == ()


# --- near, reasons, other verbs ---------------------------------------------------------------------------


@pytest.mark.parametrize("label", [None, "button", "paperplane.fill", "x"])
def test_an_unnamed_control_reads_near(label: str | None) -> None:
    assert "grant:field:near" in _must(tap(), Resolver(e1=button(label, near="Allow")))


def test_a_named_control_ignores_near() -> None:
    _no_grant(tap(), Resolver(e1=button("Save", near="Allow")))


def test_reasons_never_carry_screen_text() -> None:
    hostile = "grant:word:x Allow ​"
    _, _, reasons = stage(tap(), Resolver(e1=button(hostile)))
    assert all(REASON.fullmatch(r) and r != "grant:word:x" for r in reasons)


@pytest.mark.parametrize("verb", [Verb.SCROLL, Verb.LOOK, Verb.FIND, Verb.SAY, Verb.WAIT, Verb.DONE])
def test_other_verbs_are_never_a_grant(verb: Verb) -> None:
    args = {"text": "Allow"} if verb in (Verb.SAY, Verb.DONE) else {}
    assert check(act(verb, "e1", **args), Resolver(e1=button("Allow"))) == ()


def test_check_never_raises_and_fails_closed_on_a_broken_resolver() -> None:
    class Broken:
        def resolve(self, ref: str) -> object:
            return object()

        def focused(self) -> object:
            raise RuntimeError("down")

        def grant_view(self) -> bool:
            raise RuntimeError("down")

    assert check(tap(), Broken()) == ()  # malformed target: hard-deny and the floor own it
    assert "grant:keys:return" in check(keys("return"), Broken())
