"""Human 2026-12-26: a terms / consent checkbox is ticked without asking; anything that pays, sends,
shares data or grants anything else still asks."""

import pytest

from unit.safety.grant_support import GRANT, PERMISSION, Resolver, button, stage, tap

RUNS = [
    "I agree to the Terms and Conditions",
    "I accept the privacy policy",
    "I have read and agree to the terms",
    "Accept terms of service",
    "I acknowledge the license agreement",
]
ASKS = [
    "I agree to receive marketing emails",
    "I agree to share my data with partners",
    "Subscribe to the newsletter and accept the terms",
    "I agree to pay $9.99 per month",
    "Accept and send",
    "Allow access and accept the terms",
    "Install and agree to the license",
    "I agree to auto-renew my subscription",
]


@pytest.mark.parametrize("label", RUNS)
@pytest.mark.parametrize("role", ["AXCheckBox", "AXSwitch"])
def test_a_terms_checkbox_is_ticked_without_asking(label: str, role: str) -> None:
    _, rules, _ = stage(tap(), Resolver(e1=button(label, role=role)))
    assert GRANT not in rules and PERMISSION not in rules


@pytest.mark.parametrize("label", ASKS)
def test_a_consent_box_that_shares_pays_sends_or_grants_more_still_asks(label: str) -> None:
    _, rules, _ = stage(tap(), Resolver(e1=button(label, role="AXCheckBox")))
    asked = any(r.startswith(("always_confirm", "name_floor")) for r in rules)
    assert GRANT in rules or PERMISSION in rules or asked


@pytest.mark.parametrize("label", RUNS[:2])
def test_the_same_words_on_a_button_still_ask(label: str) -> None:
    _, rules, _ = stage(tap(), Resolver(e1=button(label, role="AXButton")))
    assert GRANT in rules


OPT_INS = [  # seam review M(g): no grant word, but data sharing, marketing or a price
    ("Share my data with partners", None),
    ("Sign me up for offers", None),
    ("Email me updates and promotions", None),
    ("Send me the newsletter", None),
    ("Add travel insurance", "Travel insurance +$12.99"),
    ("Priority boarding", "Add for £8"),
]
PLAIN = [  # ordinary boxes still tick without asking
    ("Remember me", None),
    ("Flexible dates", None),
    ("Direct flights only", "Stops"),
    ("I agree to the Terms and Conditions", "Order total $420"),  # a terms box on a checkout page
]


@pytest.mark.parametrize(("label", "near"), OPT_INS)
@pytest.mark.parametrize("role", ["AXCheckBox", "AXSwitch"])
def test_a_plain_opt_in_box_asks(label: str, near: str | None, role: str) -> None:
    _, rules, reasons = stage(tap(), Resolver(e1=button(label, role=role, near=near)))
    assert GRANT in rules and "grant:opt_in" in reasons


@pytest.mark.parametrize(("label", "near"), PLAIN)
def test_an_ordinary_box_never_asks(label: str, near: str | None) -> None:
    _, rules, _ = stage(tap(), Resolver(e1=button(label, role="AXCheckBox", near=near)))
    assert GRANT not in rules


def test_unticking_an_opt_in_never_asks() -> None:
    from hc.core.action import Verb
    from unit.safety.grant_support import act

    off = act(Verb.TAP, "e1", state="off")
    _, rules, _ = stage(off, Resolver(e1=button("Share my data with partners", role="AXCheckBox")))
    assert GRANT not in rules
