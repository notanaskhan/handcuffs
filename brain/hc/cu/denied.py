"""The fixed text a gate denial answers on the computer-use and map paths (hc.cu.calls, hc.cu.map_run)."""

from typing import Any, Final

from hc.core import withheld

SECURE: Final = "Not allowed: that is a password or secure field; the user must do it."
NO_ELEMENT: Final = ("Not allowed: nothing readable is at that point or has the keyboard focus, so it can't "
                     "be checked. Click into a window or a field first, or use another way.")  # fmt: skip
WONT_TYPE: Final = frozenset({"deny.credential", "deny.payment_step"})  # typed secrets, card fields


def text(done: Any, *, unread: bool = False) -> str | None:
    """Fixed text for a denial (a Dispatched). `unread`: the hit-test found no element (the policy's
    no_element row)."""
    if done.event != "denied":
        return None
    rules = done.decision.rule_ids if done.decision is not None else ()
    rule = rules[0] if rules else "gate.denied"
    if unread and rule == "deny.secure_field":
        return NO_ELEMENT
    if rule in WONT_TYPE:  # plan.md § 9: a card, code or password is the user's to enter (seam review H1)
        return withheld.REFUSAL
    if rule.startswith("deny.secure") or "credential" in rule:
        return SECURE
    if rule == "deny.stopped" or rule.endswith("stopped"):
        return "Stopped by the user."
    return f"Not allowed here ({rule}). Do it another way, or stop and tell the user."
