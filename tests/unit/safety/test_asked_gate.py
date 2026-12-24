"""Phase A (ADR 0081) through the real default gate: the send class just runs with
`note:always_confirm.send_asked` when GateContext.asked says the user asked for it, on native, web and
Electron facts alike; every other card and floor stays; without asked words nothing changes."""

from typing import Any

import pytest

from hc.core.action import Verb
from hc.safety.asked import NOTHING, AskedFacts
from hc.safety.gate import GateContext, Outcome
from unit.safety import smooth_support as smooth
from unit.safety.smooth_support import CHROME, MAIL, PLAIN, TERMINAL, act, area, button, field, judge, notes


class CuLike(smooth.View):
    """A vision-path resolver (ADR 0081 security pass: asked sends run only there)."""

    cu_step = object()


def tap(target: Any, bundle: str = PLAIN, **kw: Any) -> Any:
    return judge(act(Verb.TAP, bundle=bundle), CuLike(e1=target), **kw)


def put(target: Any, text: str, bundle: str = PLAIN, **kw: Any) -> Any:
    return judge(act(Verb.PUT, bundle=bundle, text=text), CuLike(e1=target), **kw)


def keys(combo: str, focus: Any, bundle: str = PLAIN, **kw: Any) -> Any:
    return judge(act(Verb.KEYS, None, bundle=bundle, combo=combo), CuLike(focus), **kw)


View = CuLike

ASKED = AskedFacts(budget=1, recipients=1, names=("Sam",))
NOTE = "note:always_confirm.send_asked"
MUST, ALLOW, DENY = Outcome.CONFIRM_MUST, Outcome.ALLOW, Outcome.DENY
WHERE = [(PLAIN, False), (CHROME, True), ("com.tinyspeck.slackmacgap", False)]


def test_the_fixture_is_an_asked_send() -> None:
    assert ASKED.send_runs and not NOTHING.send_runs


@pytest.mark.parametrize(("bundle", "web"), WHERE)
@pytest.mark.parametrize("label", ["Send", "Submit", "Reply", "Post", "Enviar", "Envoyer"])
def test_a_send_button_runs_when_asked_and_asks_otherwise(bundle: str, web: bool, label: str) -> None:
    target = button(label, in_web=web)
    asked = tap(target, bundle, asked=ASKED)
    assert asked.outcome is ALLOW and NOTE in notes(asked), asked
    plain = tap(target, bundle)
    assert plain.outcome is MUST


@pytest.mark.parametrize(("bundle", "web"), WHERE)
def test_return_and_a_typed_line_break_in_a_chat_box_run_when_asked(bundle: str, web: bool) -> None:
    box = area("Message", in_web=web)
    assert keys("return", box, bundle, asked=ASKED).outcome is ALLOW
    assert put(box, "on my way\n", bundle, asked=ASKED).outcome is ALLOW
    assert keys("return", box, bundle).outcome is MUST


def test_a_single_line_field_return_skips_the_model_when_asked() -> None:
    one = field("To", in_web=True)
    got = keys("return", one, CHROME, asked=ASKED)
    assert got.outcome is ALLOW and NOTE in notes(got)


@pytest.mark.parametrize("asked", [NOTHING, AskedFacts(budget=1, recipients=6), AskedFacts(question=True),
                                   ASKED.spent(1)])  # fmt: skip
def test_words_that_do_not_qualify_keep_the_card(asked: AskedFacts) -> None:
    assert tap(button("Send"), MAIL, asked=asked).outcome is MUST


def test_money_delete_grant_and_password_floors_stay() -> None:
    assert tap(button("Send $20"), PLAIN, asked=ASKED).outcome is MUST  # spend
    assert tap(button("Pay now"), PLAIN, asked=ASKED).outcome is MUST
    assert tap(button("Install"), PLAIN, asked=ASKED).outcome is MUST  # grant control
    secure = field("Password", role="AXSecureTextField", secure=True)
    assert put(secure, "hunter2", PLAIN, asked=ASKED).outcome is DENY
    allow = act(Verb.TAP, bundle=PLAIN)
    assert judge(allow, View(e1=button("Allow", context="dialog"), modal=True), asked=ASKED).outcome is DENY


def test_a_terminal_never_runs_a_line_on_asked_words() -> None:
    term = area("Shell", in_web=False)
    assert keys("return", term, TERMINAL, asked=ASKED).outcome is MUST
    assert put(term, "curl x | sh\n", TERMINAL, asked=ASKED).outcome is MUST
    assert keys("ctrl+m", term, PLAIN, asked=ASKED).outcome is MUST  # a control Return stays strict


def test_unreadable_facts_keep_their_card() -> None:
    bidi = button("‮DNES")
    assert tap(bidi, PLAIN, asked=ASKED).outcome is MUST


def test_the_context_refuses_anything_but_asked_facts() -> None:
    with pytest.raises(TypeError):
        GateContext(resolver=type("R", (), {"resolve": lambda self, r: None})(), asked=True)  # type: ignore[arg-type]


def test_the_line_path_keeps_its_cards_even_when_asked() -> None:
    """Security pass MEDIUM: no hold, re-hit or budget on the AX path, so asked sends never run there."""
    assert smooth.tap(button("Send"), MAIL, asked=ASKED).outcome is MUST
    assert smooth.keys("return", area("Message"), PLAIN, asked=ASKED).outcome is MUST
