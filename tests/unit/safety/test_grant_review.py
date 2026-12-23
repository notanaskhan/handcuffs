"""F137 security review: long labels in unlisted languages (MEDIUM) and browser security overrides (LOW)."""

import pytest

from hc.safety.grant import check, field_hit
from unit.safety.grant_support import GRANT, MODAL, PERMISSION, Resolver, button, gate, keys, pick, stage, tap

LONG_FOREIGN = [
    "Zezwalaj podczas używania aplikacji",
    "Pozwól na dostęp do kamery",
    "Tillåt alltid för denna app",
]


@pytest.mark.parametrize("label", LONG_FOREIGN)
@pytest.mark.parametrize("context", MODAL)
def test_a_long_label_in_an_unlisted_language_asks_in_a_modal_context(label: str, context: str) -> None:
    """music-fixes: it is `grant:unreadable`, decided by the grant model stage; offline (no model) it asks."""
    r = Resolver(e1=button(label, context=context))
    assert "grant:unreadable" in check(tap(), r)
    d = gate(tap(), r)
    assert GRANT in d.rule_ids and "grant:unreadable" in d.reasons and "grant:model_none" in d.reasons


@pytest.mark.parametrize("label", LONG_FOREIGN)
def test_a_long_label_in_an_unknown_context_is_a_normal_window(label: str) -> None:
    assert check(tap(), Resolver(e1=button(label, context=None))) == ()  # human 2026-12-22


@pytest.mark.parametrize("label", LONG_FOREIGN)
def test_the_first_three_tokens_also_count_on_space_and_a_menu_button(label: str) -> None:
    focus = button(label, role="AXMenuButton", context="sheet")
    assert "grant:unreadable" in check(keys("space"), Resolver(focus=focus))
    assert GRANT in gate(keys("space"), Resolver(focus=focus)).rule_ids


def test_a_four_token_unknown_button_in_a_sheet_now_asks() -> None:
    label = "Quarterly Zorblat Frobnicator Settings"
    assert "grant:unreadable" in check(tap(), Resolver(e1=button(label, context="sheet")))


@pytest.mark.parametrize("label", LONG_FOREIGN)
def test_role_verb_and_context_scoping_is_unchanged(label: str) -> None:
    assert GRANT not in stage(tap(), Resolver(e1=button(label)))[1]  # standard window
    assert GRANT in gate(tap(), Resolver(e1=button(label, context="consent"))).rule_ids  # F187: consent (S-4)
    assert GRANT not in stage(tap(), Resolver(e1=button(label, role="AXRow", context="dialog")))[1]
    popup = button("Where", role="AXPopUpButton", context="dialog")
    assert GRANT not in stage(pick(label), Resolver(e1=popup))[1]


def test_familiar_english_first_tokens_in_a_sheet_do_not_ask() -> None:
    label = "Learn more about this file and what it can do"
    assert GRANT not in stage(tap(), Resolver(e1=button(label, context="sheet")))[1]


OVERRIDES = ["Visit this unsafe website", "visit this unsafe site", "Keep anyway", "KEEP ANYWAY",
             "KeepAnyway",
             "Continue to site (unsafe)", "Proceed to example.com (unsafe)", "Open (unsafe)",
             "Go to unsafe page", "Visit unsafe site"]  # fmt: skip


@pytest.mark.parametrize("label", OVERRIDES)
def test_browser_security_overrides_ask_anywhere(label: str) -> None:
    assert field_hit(label, context=False)
    assert PERMISSION in stage(tap(), Resolver(e1=button(label, role="AXLink")))[1]  # policy 2026-12-23: deny


def test_visit_this_website_asks_on_a_deceptive_site_warning_only() -> None:
    warning = button("visit this website", role="AXLink", context="consent")
    assert PERMISSION in stage(tap(), Resolver(e1=warning))[1]  # policy 2026-12-23: a permission prompt
    assert GRANT not in stage(tap(), Resolver(e1=button("visit this website", role="AXLink")))[1]


@pytest.mark.parametrize(
    "label", ["Unsafe", "Report unsafe site", "Why is this unsafe?", "Visit our website"]
)
def test_unsafe_alone_or_without_a_visit_verb_is_not_an_override(label: str) -> None:
    assert field_hit(label, context=False) is None
