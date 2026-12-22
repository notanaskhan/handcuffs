"""chrome-focus (ADR 0066): the whole gate on a Chrome keys action while Chrome reports no focused element
(it reports none while another app is frontmost), and on Chrome's real address bar once the pin is shipped."""

import pytest

from hc.safety import omnibox_pins
from hc.safety.gate import Outcome
from unit.safety.search_support import CHROME, judge, omnibox, short

NAVIGATE = ["cmd+l", "cmd+t", "cmd+n", "cmd+f", "cmd+g", "cmd+shift+t", "cmd+shift+n", "ctrl+tab",
            "ctrl+shift+tab", "cmd+left", "cmd+right"]  # fmt: skip


@pytest.mark.parametrize("combo", NAVIGATE)
def test_browser_shortcuts_run_with_no_reported_focus(combo: str) -> None:
    assert short(judge(None, combo, bundle=CHROME, ui=None)) == ("allow", ())


def test_close_tab_with_no_reported_focus_runs_as_a_close() -> None:
    d = judge(None, "cmd+w", bundle=CHROME, ui=None)
    assert d.outcome is Outcome.ALLOW, d.rule_ids


@pytest.mark.parametrize("combo", ["cmd+r", "cmd+1"])
def test_unlisted_shortcuts_pass_hard_deny_but_keep_their_ask(combo: str) -> None:
    d = judge(None, combo, bundle=CHROME, ui=None)
    assert "deny.secure_field" not in d.rule_ids
    assert d.outcome is not Outcome.ALLOW, d.rule_ids  # keys:unlisted asks, as before


@pytest.mark.parametrize("combo", ["a", "space", "return", "cmd+v", "cmd+return", "cmd+q", "cmd+a", "ctrl+y"])
def test_typing_paste_submit_and_quit_stay_denied_with_no_reported_focus(combo: str) -> None:
    d = judge(None, combo, bundle=CHROME, ui=None, sends=True, spends=True)
    assert d.outcome is Outcome.DENY and d.rule_ids[0] == "deny.secure_field", (combo, d.rule_ids)


def test_shipped_chrome_pin_matches_the_probed_address_bar() -> None:
    chrome = [p for p in omnibox_pins.PINS if p.bundle_id == CHROME]
    assert len(chrome) == 1
    pin = chrome[0]
    assert (pin.role, pin.subrole, pin.label) == ("AXTextField", None, "Address and search bar")


def test_return_in_chromes_address_bar_just_runs_with_the_shipped_pins() -> None:
    assert short(judge(omnibox(), bundle=CHROME, ui=None)) == ("allow", ())
    assert short(judge(omnibox(value="youtube.com"), bundle=CHROME, ui=None)) == ("allow", ())


@pytest.mark.parametrize(
    "focus",
    [
        omnibox(in_web=True),
        omnibox(label="Address and search bar "),
        omnibox(value="javascript:alert(1)"),
        omnibox(value=""),
        omnibox(secure=True, value=None),
        omnibox(window_default_button=None),
    ],
    ids=["in-page-imitation", "label-differs", "javascript", "empty", "secure", "default-button-unknown"],
)
def test_return_elsewhere_or_with_odd_text_is_still_a_send(focus: object) -> None:
    d = judge(focus, bundle=CHROME, ui=None)  # type: ignore[arg-type]
    assert d.outcome is not Outcome.ALLOW, d.rule_ids


def test_return_with_no_reported_focus_is_still_denied() -> None:
    d = judge(None, bundle=CHROME, ui=None, sends=True)
    assert d.outcome is Outcome.DENY and d.rule_ids[0] == "deny.secure_field"
