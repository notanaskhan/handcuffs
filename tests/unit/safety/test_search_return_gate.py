"""F186 gate table through the real stages (contract § 3 steps 2-7, 10, 12; D2 Sends-on card, R2-2 card).

Labels Reads on, Types on, Sends off, Spends off; ui "en"; context "none"; unless a row says otherwise.
"Today" literals were computed on main 3dfda0f with the same rig.
"""

import pytest

from hc.safety.intent import TargetInfo, classify
from hc.safety.label_stage import LabelStage
from hc.safety.search_return import SEARCH_RETURN
from hc.safety.stages import AlwaysConfirmStage
from unit.safety.search_support import (
    CHROME,
    FIXTURE,
    SEND_OFF,
    SEND_ON,
    SEND_SPENDS_OFF,
    View,
    context,
    judge,
    keys,
    search,
    short,
)
from unit.safety.test_search_return import QUALIFYING, STILL_SEND

ALLOW = ("allow", ())
UNCERTAIN = ("confirm_must", ("always_confirm.uncertain",))

# Rows whose "today" differs from the plain text-field send (other stages add their own rule ids).
SPECIAL_TODAY = {
    "secure-flag": {False: ("deny", ("deny.secure_field", "label.sends", "always_confirm.send")),
                    True: ("deny", ("deny.secure_field", "always_confirm.send"))},
    "search-role-secure": {False: ("deny", ("deny.secure_field", "label.sends", "always_confirm.send")),
                           True: ("deny", ("deny.secure_field", "always_confirm.send"))},
    "secure-role": {False: ("deny", ("deny.secure_field", "label.sends", "always_confirm.send",
                                     "name_floor.unknown")),
                    True: ("deny", ("deny.secure_field", "always_confirm.send", "name_floor.unknown"))},
    "button-with-subrole": {False: ("deny", ("label.sends", "always_confirm.send", "name_floor.unknown")),
                            True: ("confirm_must", ("always_confirm.send", "name_floor.unknown"))},
}  # fmt: skip
GRANT_CONTEXTS = {"sheet", "dialog", "popover", "consent", "context-unset"}


@pytest.mark.parametrize("focus", QUALIFYING)
@pytest.mark.parametrize("combo", ["return", "enter"])
def test_qualifies(focus: TargetInfo, combo: str) -> None:
    ctx = context(View(focus))
    assert LabelStage()(keys(combo), ctx).outcome.value == "allow"
    assert "always_confirm.send" not in AlwaysConfirmStage()(keys(combo), ctx).rule_ids
    assert short(judge(focus, combo)) == ALLOW
    assert classify(keys(combo), View(focus)).reasons == (SEARCH_RETURN,)  # an allow carries no reasons


def _today(name: str, sends: bool) -> tuple[str, tuple[str, ...]]:
    if name in SPECIAL_TODAY:
        return SPECIAL_TODAY[name][sends]
    if name in GRANT_CONTEXTS:
        base = SEND_ON if sends else SEND_OFF
        return base[0], (*base[1], "always_confirm.grant")
    return SEND_ON if sends else SEND_OFF


@pytest.mark.parametrize("name", sorted(STILL_SEND))
@pytest.mark.parametrize("sends", [False, True])
def test_still_send(name: str, sends: bool) -> None:
    d = judge(STILL_SEND[name], sends=sends, spends=sends)
    assert short(d) == _today(name, sends)
    assert SEARCH_RETURN not in d.reasons


def test_focus_none_is_todays_send() -> None:
    assert short(judge(None)) == (
        "deny",
        ("deny.secure_field", "label.sends", "always_confirm.send", "name_floor.unknown"),
    )  # fmt: skip


def test_resolver_error_is_send() -> None:
    d = judge(search())  # sanity: qualifies
    assert short(d) == ALLOW
    view = View(search(), error=True)
    from unit.safety.search_support import decide

    assert decide(keys(), context(view)).outcome.value == "deny"


@pytest.mark.parametrize(
    "combo", ["cmd+return", "shift+return", "alt+return", "ctrl+return", "cmd+shift+return"]
)
def test_modifiers_are_todays_send(combo: str) -> None:
    rule_ids = short(judge(search(), combo))
    assert rule_ids == SEND_OFF


# --- step 7 / R2-2: in-page search fields --------------------------------------------------------------


@pytest.mark.parametrize("modal_rows", [False])
def test_web_search_field_card_in_non_browser_english(modal_rows: bool) -> None:
    assert short(judge(search(in_web=True), bundle=FIXTURE)) == UNCERTAIN


def test_web_search_field_in_browser_card_only_uncertain() -> None:
    assert short(judge(search(in_web=True), bundle=CHROME, ui=None)) == UNCERTAIN


@pytest.mark.parametrize("sends", [False, True])
def test_web_search_field_same_decision_with_submit_and_pay_rows(sends: bool) -> None:
    # The decision reads only the focus: other rows (Submit, Pay $5) in the view neither grant nor remove it.
    alone = judge(search(in_web=True), bundle=FIXTURE, sends=sends, spends=sends)
    view = View(search(in_web=True))
    view.targets = {"e2": TargetInfo(role="AXButton", label="Submit", context="none"),  # type: ignore[attr-defined]
                    "e3": TargetInfo(role="AXButton", label="Pay $5", context="none")}  # fmt: skip
    from unit.safety.search_support import decide

    with_rows = decide(keys(bundle=FIXTURE), context(view, bundle=FIXTURE, sends=sends, spends=sends))
    assert short(alone) == short(with_rows)


@pytest.mark.parametrize(
    "focus",
    [
        search(in_web=True, subrole=None, label="Search"),
        search(in_web=True, subrole=None, label=None, value="Search"),
        search(in_web=True, subrole=None, label=None, near="Search YouTube"),
        search(in_web=True, subrole=None, label="search-box"),
        search(in_web=True, subrole="AXLandmarkSearch", role="AXGroup", label="search"),
    ],
)
def test_web_text_never_qualifies(focus: TargetInfo) -> None:
    assert short(judge(focus, bundle=FIXTURE))[0] == "deny"


# --- step 10: Spends off ------------------------------------------------------------------------------


def test_spends_off_search_return_is_not_label_unknown() -> None:
    d = judge(search(), sends=True, spends=False)
    assert "label.unknown" not in d.rule_ids
    assert short(d) == SEND_ON  # D2: Sends on keeps today's card


def test_spends_off_non_search_return_is_todays_label_unknown() -> None:
    assert short(judge(search(subrole=None), sends=True, spends=False)) == SEND_SPENDS_OFF


def test_spends_off_sends_off_search_return_allows() -> None:
    assert short(judge(search(), sends=False, spends=False)) == ALLOW


# --- step 12 / D2 / R2-8: Sends on keeps today's card ---------------------------------------------------


@pytest.mark.parametrize("focus", QUALIFYING)
def test_parity_sends_on_card_sends_off_allow(focus: TargetInfo) -> None:
    assert short(judge(focus, sends=True, spends=True)) == SEND_ON
    assert short(judge(focus, sends=False, spends=False)) == ALLOW


# --- Rev 3 (security review MEDIUM): a default button fires on Return, so the field's Return is a send ------


@pytest.mark.parametrize("default", [True, None])
@pytest.mark.parametrize("focus", QUALIFYING)
def test_default_button_keeps_todays_send(default: bool | None, focus: TargetInfo) -> None:
    from dataclasses import replace

    pay = replace(focus, window_default_button=default)
    assert short(judge(pay)) == SEND_OFF  # Sends off: denied, as before F186
    assert short(judge(pay, sends=True, spends=True)) == SEND_ON  # the send card names a send
    assert short(judge(pay, sends=True, spends=False)) == SEND_SPENDS_OFF  # unsure kept: it may pay
