"""v1.25 live map: the wire `args.map` a map Action stands for (hc.cu.map_view builds both; hc.safety.cu_body
checks a ticket's body against this, so a body never carries facts the gate didn't judge)."""

from typing import Any

from hc.core.action import Action, Verb

KINDS = ("click", "focus", "type", "key", "choose", "set", "slide", "hover", "drag", "append")
EXPECTED = ("page", "menu", "control", "text", "search", "scroll", "any")
VERB = {
    "click": Verb.TAP,
    "focus": Verb.TAP,
    "type": Verb.PUT,
    "key": Verb.KEYS,
    "choose": Verb.PICK,
    "set": Verb.TAP,
    "slide": Verb.TAP,
    "hover": Verb.SCROLL,
    "drag": Verb.TAP,
    "append": Verb.PUT,
}  # v1.28: choose an item (the value is the pick's item), set a state (on | off); v1.29: slide a slider to a
# value (a press that changes a value, like `set`), hover (a pointer move, like the vision `mouse_move`), drag
# (a press, moves and a release, like the vision `left_click_drag`); v1.32: append (typing after what the
# field holds: judged as typing, a leading line break like any typed line break)

# v1.28: choosing into a text field types the value (then presses the matching suggestion): it is judged as
# typing (`put`), so every typing rule (card numbers, credentials, fenced text) applies to it
TEXT_ROLES = frozenset({"AXTextField", "AXTextArea", "AXSearchField", "AXComboBox", "AXSecureTextField"})

__all__ = ["EXPECTED", "KINDS", "TEXT_ROLES", "VERB", "verb_of", "wire_map"]


def verb_of(kind: str, role: object) -> Verb | None:
    """The verb the gate judges a map action of `kind` on an element of `role` as."""
    if kind == "choose" and role in TEXT_ROLES:
        return Verb.PUT
    return VERB.get(kind)


def wire_map(action: Action) -> dict[str, Any] | None:
    """The `args.map` a map Action stands for, exactly as the gate judged it; None when malformed."""
    a = action.args
    kind = a.get("kind")
    if a.get("cu") != "map_act" or kind not in VERB or verb_of(kind, a.get("role")) is not action.verb:
        return None
    element, version, expected = a.get("element"), a.get("version"), a.get("expected")
    role, label, sensitive = a.get("role"), a.get("label"), a.get("sensitive")
    near, inferred = a.get("near"), a.get("inferred")
    if type(element) is not int or type(version) is not int or expected not in EXPECTED:
        return None
    if type(role) is not str or type(label) is not str or type(near) is not str or sensitive not in (0, 1):
        return None
    if inferred not in (0, 1):
        return None
    drop = _drop(a) if kind == "drag" else None
    if kind == "drag" and drop is None:
        return None
    return {"map_version": version, "element_id": element, "kind": kind, "expected": expected,
            "judged": {"role": role, "label": label or None, "near": near or None, "inferred": inferred == 1,
                       "sensitive": sensitive == 1}, "drop": drop}  # fmt: skip


def _drop(a: Any) -> dict[str, Any] | None:
    """v1.29: a drag's drop target as the gate judged it (the Action's `drop_*` args)."""
    element, role, label = a.get("drop_element"), a.get("drop_role"), a.get("drop_label")
    near, inferred, sensitive = a.get("drop_near"), a.get("drop_inferred"), a.get("drop_sensitive")
    if type(element) is not int or type(role) is not str or type(label) is not str or type(near) is not str:
        return None
    if inferred not in (0, 1) or sensitive not in (0, 1):
        return None
    return {
        "element_id": element,
        "judged": {
            "role": role,
            "label": label or None,
            "near": near or None,
            "inferred": inferred == 1,
            "sensitive": sensitive == 1,
        },
    }
