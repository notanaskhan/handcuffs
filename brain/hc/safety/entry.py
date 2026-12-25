"""Entry controls: form fields a click fills in or selects, never presses to spend (human 2026-12-26: a
sign-up form asked "payment authorization" on every field click). Single purpose, no imports from the gate.

`entry_control(target)`: the element's role (or subrole) is a text field or area, a search field, a combo
box, a date or time field, a radio button, a checkbox or switch, or a pop-up (select). Clicking one focuses,
ticks or opens it; the choice that follows is its own action (a picked item is still read, hc.safety.spend).
Not entry: a toggle button (an AXCheckBox with subrole AXToggle is a button that stays pressed, so it can
buy), and every other role, unknown ones included (a hit inside a button keeps the button's reading).
A payment-card field is the policy table's `deny.payment_step`, not this module's.
"""

from typing import Any

ENTRY_ROLES = frozenset({
    "AXTextField", "AXTextArea", "AXSearchField", "AXComboBox", "AXDateField", "AXTimeField",
    "AXRadioButton", "AXCheckBox", "AXPopUpButton",
})  # fmt: skip
ENTRY_SUBROLES = frozenset({"AXSearchField", "AXSwitch"})
BUTTON_SUBROLES = frozenset({"AXToggle"})


def entry_control(target: Any) -> bool:
    """Whether a click on this element only fills in or selects (see above); False when unsure."""
    role, subrole = getattr(target, "role", None), getattr(target, "subrole", None)
    if subrole in BUTTON_SUBROLES:
        return False
    return role in ENTRY_ROLES or subrole in ENTRY_SUBROLES


__all__ = ["ENTRY_ROLES", "entry_control"]
