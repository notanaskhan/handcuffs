"""Human 2026-12-26: filling a sign-up form by voice (first name, last name, gender, date of birth) asked
"payment authorization" (always_confirm.spend) on vision clicks with no payment field on the page.

Root cause: the always-confirm money reading (hc.safety.spend.spend_press) and the classifier's spend stems
read the label, item and near text of the clicked element. A click into a form field (text field, select,
date field, radio, checkbox) doesn't spend, yet a year ("1990"), a date ("01/15/1990", "01/1990"), a
"Step 1/3" or a "Get started" heading as the field's label or near text read as money. The fix: a click into
an entry control is never a money press (a picked item is still read), and year- and date-like numbers are
never money on the wide reading. A real "Pay $49.99" / "Buy now" / "Confirm order" next to a total still asks.

Fixtures imitate the client's hit facts on a web sign-up form (hc.cu.view.CuView over the real default gate).
"""

import asyncio
from typing import Any

import pytest

from hc.core.action import Action, Verb
from hc.core.claims import ClaimRegistry
from hc.core.ids import ActionId, TurnId
from hc.cu.view import CuView
from hc.safety.cu_body import CuStep
from hc.safety.gate import Gate, GateContext, GateDecision, Mode, Outcome
from hc.safety.intent import TargetInfo
from unit.safety.smooth_support import AGENT, CHROME, all_on, app
from unit.safety.stage_support import stages_without_pre_undo

SPEND = "always_confirm.spend"
FOOTER = "Premium plan $9.99/month"  # a price elsewhere on the page


def hit(role: str | None, label: str | None = None, near: str | None = None, value: str | None = None,
        subrole: str | None = None, in_web: bool = True) -> TargetInfo:  # fmt: skip
    return TargetInfo(role=role or "AXUnknown", label=label, near=near, value=value, subrole=subrole,
                      context="none", in_web=in_web, window_default_button=False, in_search=False,
                      in_toolbar=False, autocomplete=False)  # fmt: skip


def click(target: TargetInfo, verb: Verb = Verb.TAP, **args: Any) -> GateDecision:
    base: dict[str, Any] = {"cu": "left_click", "x": 5, "y": 6} if verb is Verb.TAP else {}
    action = Action(id=ActionId.new(), agent=AGENT, app=app(CHROME), verb=verb, target="e1",
                    args={**base, **args}, turn=TurnId("trn_form"))  # fmt: skip
    step = CuStep(shot_id="shot_0123456789abcdef", member="left_click",
                  args={"point": {"x": 5, "y": 6}}, fingerprint="fp_00000000000000aa")  # fmt: skip
    claims = ClaimRegistry()
    claims.claim(AGENT, app(CHROME))
    ctx = GateContext(resolver=CuView(step, target=target), mode=Mode.LIVE, ui_language="en",
                      allowed_apps=(app(CHROME),), claims=claims, labels=all_on())  # fmt: skip
    return asyncio.run(Gate(stages_without_pre_undo()).decide(action, ctx))


FIELD_CLICKS: dict[str, TargetInfo] = {
    "first name, unnamed field": hit("AXTextField", near="First name"),
    "last name, near a get-started form": hit("AXTextField", near="Get started"),
    "email in an order-free sign-up": hit("AXTextField", label="Email", near="Create your account"),
    "field near a page price": hit("AXTextField", label="First name", near=FOOTER),
    "field in a step 1/3 form": hit("AXTextField", near="Step 1/3"),
    "masked dob text": hit("AXTextField", near="Date of birth", value="01/15/1990"),
    "dob month/year text": hit("AXTextField", near="Birth month", value="01/1990"),
    "date field": hit("AXDateField", near="Date of birth", value="1990-01-15"),
    "date field label is the date": hit("AXDateField", label="01/15/1990"),
    "year select": hit("AXPopUpButton", label="1990", near="Date of birth"),
    "year select by value": hit("AXPopUpButton", value="1990", near="Year"),
    "year combo": hit("AXComboBox", value="1990", near="Get your year"),
    "gender radio": hit("AXRadioButton", label="Female", near="Gender"),
    "unnamed radio near get started": hit("AXRadioButton", near="Get started"),
    "terms checkbox near order words": hit("AXCheckBox", label="I am over 18", near="Order of steps"),
    "switch": hit("AXCheckBox", label="Remember me", subrole="AXSwitch", near="Get started"),
    "search field subrole": hit("AXTextField", subrole="AXSearchField", near="Buy and sell"),
    "year menu item": hit("AXMenuItem", label="1990"),
    "day menu item": hit("AXMenuItem", label="31"),
    "static date text": hit("AXStaticText", value="01/15/1990", near="Date of birth"),
    "group around a date": hit("AXGroup", near="01/1990"),
}


@pytest.mark.parametrize("name", list(FIELD_CLICKS))
def test_a_click_into_a_form_field_never_asks_spend(name: str) -> None:
    d = click(FIELD_CLICKS[name])
    assert SPEND not in d.rule_ids, (name, d.rule_ids, d.reasons)
    assert "money:press" not in d.reasons, (name, d.reasons)


def test_picking_a_year_from_a_select_never_asks_spend() -> None:
    d = click(hit("AXPopUpButton", near="Date of birth"), Verb.PICK, item="1990")
    assert SPEND not in d.rule_ids, d.reasons


SPEND_CLICKS: dict[str, TargetInfo] = {
    "pay button": hit("AXButton", label="Pay $49.99"),
    "buy now button": hit("AXButton", label="Buy now", near="Total $49.99"),
    "confirm order button": hit("AXButton", label="Confirm order", near="Total $49.99"),
    "pay text inside a button": hit("AXStaticText", value="Pay", near="Pay $49.99"),
    "unnamed image in a buy button": hit("AXImage", near="Buy now"),
    "buy link": hit("AXLink", label="Buy now"),
    "priced menu item": hit("AXMenuItem", label="$4.99 / month"),
    "toggle button that buys": hit("AXCheckBox", label="Buy now", subrole="AXToggle"),
    "year-priced button": hit("AXButton", label="Pay 1990"),
    "priced checkbox agreement": hit("AXCheckBox", label="I agree to pay $9.99 per month"),
    "haspopup pay button (a pop-up in Chrome)": hit("AXPopUpButton", label="Pay $49.99", in_web=True),
}


@pytest.mark.parametrize("name", list(SPEND_CLICKS))
def test_a_real_buy_press_still_asks_spend(name: str) -> None:
    d = click(SPEND_CLICKS[name])
    assert d.outcome is Outcome.CONFIRM_MUST and SPEND in d.rule_ids, (name, d.rule_ids, d.reasons)


def test_a_priced_item_picked_from_a_select_still_asks() -> None:
    d = click(hit("AXPopUpButton", label="Plan"), Verb.PICK, item="$49.99 / year")
    assert SPEND in d.rule_ids, d.reasons


BUY_LABELS = ["Buy now", "Buy now ▾", "Place order", "Complete purchase", "Checkout", "Subscribe", "Upgrade",
              "Start free trial", "Get Premium", "Auto-renew", "Upgrade to annual"]  # fmt: skip
LABEL_READ = {"pop-up": ("AXPopUpButton", None), "combo": ("AXComboBox", None),
              "checkbox": ("AXCheckBox", None), "switch": ("AXCheckBox", "AXSwitch")}  # fmt: skip


@pytest.mark.parametrize("kind", list(LABEL_READ))
@pytest.mark.parametrize("label", BUY_LABELS)
def test_a_purchase_word_on_a_selectable_controls_own_label_still_asks(kind: str, label: str) -> None:
    """Security review HIGH 1: Chrome reports <button aria-haspopup> as a pop-up and role=switch as a
    checkbox, so a pop-up, combo or checkbox keeps the wide reading on its own label (near text and
    value stay out)."""
    role, subrole = LABEL_READ[kind]
    d = click(hit(role, label=label, subrole=subrole))
    assert d.outcome is Outcome.CONFIRM_MUST and SPEND in d.rule_ids, (kind, label, d.rule_ids, d.reasons)


# 2026-12-26: a title's number sign, a ratio or a list marker is not money; a price still is
@pytest.mark.parametrize(
    "text", ["The Hunger Games Trilogy, #1", "Track 3/12", "Item *2", "Q&A 2025", "Step 1 of 3!"]
)
def test_title_punctuation_next_to_a_digit_is_not_money(text: str) -> None:
    from hc.safety.label_words import money

    assert not money([text], text.lower())


@pytest.mark.parametrize("text", ["\U0001f4b250", "50%", "$5", "Pay 1,299"])
def test_real_money_symbols_still_count(text: str) -> None:
    from hc.safety.label_words import money

    assert money([text], text.lower())
