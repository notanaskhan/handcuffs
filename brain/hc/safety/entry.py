"""Entry controls: form fields a click fills in or selects, never presses to spend (human 2026-12-26: a
sign-up form asked "payment authorization" on every field click). Single purpose, no gate imports.

`entry_control(target)`: the element's role (or subrole) is a text field or area, a search field, a combo
box, a date or time field, a radio button, a checkbox or switch, or a pop-up (select). Clicking one focuses,
ticks or opens it; the choice that follows is its own action (a picked item is still read, hc.safety.spend;
a pop-up's, combo's or checkbox's own label too, `label_read`).
Not entry: a toggle button (an AXCheckBox with subrole AXToggle is a button that stays pressed, so it can
buy), and every other role, unknown ones included (a hit inside a button keeps the button's reading).
A payment-card field is the policy table's `deny.payment_step`, not this module's.
"""

from typing import Any

from hc.core.match import FIELD_CAP, normalise

ENTRY_ROLES = frozenset({
    "AXTextField", "AXTextArea", "AXSearchField", "AXComboBox", "AXDateField", "AXTimeField",
    "AXRadioButton", "AXCheckBox", "AXPopUpButton",
})  # fmt: skip
ENTRY_SUBROLES = frozenset({"AXSearchField", "AXSwitch"})
BUTTON_SUBROLES = frozenset({"AXToggle"})
# Security review HIGH 1: Chrome reports <button aria-haspopup> as a pop-up ("Buy now ▾", a "Place order"
# opening a wallet sheet) and role=switch as a checkbox ("Auto-renew"), so these keep the wide reading on
# their own label (dates stripped); near text and value stay out. Plain text entry, date fields and radios
# read nothing.
LABEL_READ_ROLES = frozenset({"AXPopUpButton", "AXComboBox", "AXCheckBox"})
LABEL_READ_SUBROLES = frozenset({"AXSwitch"})


def label_read(target: Any) -> bool:
    """Whether an entry control's own label still gets the wide money reading (see above)."""
    role, subrole = getattr(target, "role", None), getattr(target, "subrole", None)
    return role in LABEL_READ_ROLES or subrole in LABEL_READ_SUBROLES


def toggle_button(target: Any) -> bool:
    """A toggle button (AXCheckBox / AXToggle: an aria-pressed or native toggle button) is a button."""
    return getattr(target, "subrole", None) in BUTTON_SUBROLES


def entry_control(target: Any) -> bool:
    """Whether a click on this element only fills in or selects (see above); False when unsure."""
    role, subrole = getattr(target, "role", None), getattr(target, "subrole", None)
    if subrole in BUTTON_SUBROLES:
        return False
    return role in ENTRY_ROLES or subrole in ENTRY_SUBROLES


def entry_words(target: Any, item: str) -> str:
    """What the classifier's spend stems read on an entry control: the picked item, plus the own label when
    `label_read` (normalised, as the stems expect)."""
    label = getattr(target, "label", None) if label_read(target) else None
    return normalise(" ".join(f[:FIELD_CAP] for f in (item, label) if isinstance(f, str) and f))


__all__ = ["ENTRY_ROLES", "LABEL_READ_ROLES", "entry_control", "entry_words", "label_read"]
