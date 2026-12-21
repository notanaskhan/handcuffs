"""F188 evaluator LOW 4: every pinned browser address bar is an editable role. F186's omnibox Return is
navigation because the bar is a text field, and spend and send read a Return only on a non-editable focus as a
press (hc.safety.pressed); a pin with a button-like role would blur those two readings."""

from hc.safety.intent import EDITABLE_ROLES
from hc.safety.omnibox_pins import PINS, OmniboxPin


def test_every_omnibox_pin_role_is_editable() -> None:
    assert all(pin.role in EDITABLE_ROLES for pin in PINS), [p.role for p in PINS]


def test_the_check_would_catch_a_non_editable_pin() -> None:
    bad = OmniboxPin(bundle_id="com.example.B", role="AXButton", subrole=None, label="Address",
                     browser_version="1", macos_version="26", probed="2026-12-21",
                     fixture="none")  # fmt: skip
    assert bad.role not in EDITABLE_ROLES
