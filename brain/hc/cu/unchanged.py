"""ADR 0082 ("nothing changed" honesty): the client reports, for a done click, drag, scroll or key,
whether the front window's accessibility snapshot changed (`input_result.changed`). When the last posted
step changed nothing, the loop never ends the task as done: the model is told plainly and looks again, and
an answer that still ends there says what was done and that nothing changed. Nothing here is an app, a site
or a coordinate.
"""

from typing import Any, Final

NOTE: Final = "The screen did not change after that step."
NOT_ENDED: Final = (
    "Not ended: the screen did not change after the last step. Look again, then try another way or say "
    "plainly what happened."
)
PAST: Final = {
    "left_click": "clicked",
    "right_click": "right-clicked",
    "middle_click": "clicked",
    "double_click": "double-clicked",
    "triple_click": "triple-clicked",
    "left_click_drag": "dragged",
    "scroll": "scrolled",
    "key": "pressed the key",
    "hold_key": "held the key",
}


# Security pass MEDIUM: a step the gate judged a send, a spend or a delete that then changed nothing may still
# have gone out (an in-page send the snapshot missed): never retried, the task stops and says so.
UNSURE: Final = "I may have sent it; check before I try again."
EFFECTS: Final = ("send", "spend", "pay", "delete", "trash", "submit")


def effectful(decision: Any) -> bool:
    """Whether the gate's decision named a send, spend or delete (its rule ids and notes, by effect)."""
    if decision is None:
        return False
    names = (*getattr(decision, "rule_ids", ()), *getattr(decision, "reasons", ()))
    return any(effect in str(name) for name in names for effect in EFFECTS)


def after(state: Any, member: str, decision: Any, changed: bool | None) -> str | None:
    """Records a done step's `changed`; the fixed halt text when an effectful step changed nothing."""
    state.unchanged = member if changed is False else None
    return UNSURE if changed is False and effectful(decision) else None


def answer(member: str) -> str:
    """The final sentence when the task ends right after a step that changed nothing."""
    did = PAST.get(member, "did that")
    return f"I {did} but nothing changed."


__all__ = ["EFFECTS", "NOTE", "NOT_ENDED", "PAST", "UNSURE", "after", "answer", "effectful"]
