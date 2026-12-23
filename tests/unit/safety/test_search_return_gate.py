"""F186 gate table through the real stages (contract § 3 steps 2-7, 10, 12; D2 Sends-on card, R2-2 card).

Labels Reads on, Types on, Sends off, Spends off; ui "en"; context "none"; unless a row says otherwise.
"Today" literals were computed on main 3dfda0f with the same rig.
"""

import pytest

from hc.observe.table import ElementTable, Row
from hc.safety.intent import TargetInfo, classify
from hc.safety.label_stage import LabelStage
from hc.safety.search_return import SEARCH_RETURN
from hc.safety.stages import AlwaysConfirmStage
from hc.session.resolver import ShownResolver
from unit.safety.search_support import (
    CHROME,
    FIXTURE,
    SEND_OFF,
    SEND_ON,
    SEND_SPENDS_OFF,
    View,
    context,
    decide,
    judge,
    keys,
    search,
    short,
)
from unit.safety.test_search_return import AMBIGUOUS, QUALIFYING, STILL_SEND

ALLOW = ("allow", ())
UNCERTAIN_NOTE = "note:always_confirm.uncertain"  # F187: the R2-2 in-page flag just runs with this note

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
GRANT_CONTEXTS = {"sheet", "dialog", "popover", "consent"}  # music-fixes: unset is a normal window


@pytest.mark.parametrize("focus", QUALIFYING)
@pytest.mark.parametrize("combo", ["return", "enter"])
def test_qualifies(focus: TargetInfo, combo: str) -> None:
    ctx = context(View(focus))
    assert LabelStage()(keys(combo), ctx).outcome.value == "allow"
    assert "always_confirm.send" not in AlwaysConfirmStage()(keys(combo), ctx).rule_ids
    assert short(judge(focus, combo)) == ALLOW
    assert classify(keys(combo), View(focus)).reasons == (SEARCH_RETURN,)  # an allow carries no reasons


def _today(name: str, sends: bool) -> tuple[str, tuple[str, ...]]:
    if name in AMBIGUOUS and not sends:  # ADR 0071: the label deny comes first; the Return model is skipped
        return "deny", ("label.sends",)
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


def test_web_search_field_runs_with_a_note_in_non_browser_english() -> None:
    d = judge(search(in_web=True), bundle=FIXTURE)
    assert short(d) == ALLOW and UNCERTAIN_NOTE in d.reasons  # F187: was the uncertain card


def test_web_search_field_in_browser_runs_with_a_note() -> None:
    d = judge(search(in_web=True), bundle=CHROME, ui=None)
    assert short(d) == ALLOW and UNCERTAIN_NOTE in d.reasons  # F187: was the uncertain card


def _web_view(*others: Row) -> ShownResolver:
    """A real shown view: the focused in-page search field, plus `others` (rows of the same page)."""
    focus = Row("e1", "AXTextField", "Search", flags=frozenset({"enabled", "editable", "focused"}),
                fingerprint="fp_0000000000000001", container="none", subrole="AXSearchField", in_web=True,
                window_default_button=False)  # fmt: skip
    table = ElementTable(1, "Fixture", "Window", True, "ok", "ax_rich", (focus, *others))
    resolver = ShownResolver()
    resolver.load(table, frozenset(r.ref for r in table.rows))
    return resolver


@pytest.mark.parametrize("sends", [False, True])
def test_web_search_field_same_decision_with_submit_and_pay_rows(sends: bool) -> None:
    # The decision reads only the focus: other rows of the page (Submit, Pay $5) neither grant nor remove it.
    page = {"container": "none", "in_web": True, "window_default_button": False}
    submit = Row("e2", "AXButton", "Submit", fingerprint="fp_0000000000000002", **page)  # type: ignore[arg-type]
    pay = Row("e3", "AXButton", "Pay $5", fingerprint="fp_0000000000000003", **page)  # type: ignore[arg-type]
    alone, rows = _web_view(), _web_view(submit, pay)
    assert rows.resolve("e2") is not None and rows.resolve("e3") is not None  # the rows are really there
    labels = {"bundle": FIXTURE, "sends": sends, "spends": sends}
    got_alone = decide(keys(bundle=FIXTURE), context(alone, **labels))  # type: ignore[arg-type]
    got_rows = decide(keys(bundle=FIXTURE), context(rows, **labels))  # type: ignore[arg-type]
    assert short(got_alone) == short(got_rows)
    assert short(got_rows) == ALLOW  # F187: no send card in any profile; the R2-2 flag is a note
    assert UNCERTAIN_NOTE in got_rows.reasons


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
    assert short(d) == ALLOW  # F187 (ADR 0055): no send card in any profile


def test_spends_off_non_search_return_is_todays_label_unknown() -> None:
    assert short(judge(search(subrole=None), sends=True, spends=False)) == ("deny", ("label.unknown",))
    assert short(judge(search(subrole=None, role="AXTextArea"), sends=True, spends=False)) == SEND_SPENDS_OFF


def test_spends_off_sends_off_search_return_allows() -> None:
    assert short(judge(search(), sends=False, spends=False)) == ALLOW


# --- step 12 (parity wording restored by F187, ADR 0055: L21 reversed) -----------------------------------


@pytest.mark.parametrize("focus", QUALIFYING)
def test_parity_same_outcome_with_sends_on_and_off(focus: TargetInfo) -> None:
    assert short(judge(focus, sends=True, spends=True)) == ALLOW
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
