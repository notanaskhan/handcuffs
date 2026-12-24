"""ADR 0082 ("nothing changed" honesty): the client reports, for a done click, drag, scroll or key,
whether the front window's accessibility snapshot changed (`input_result.changed`). When the last posted
step changed nothing, the loop never ends the task as done: the model is told plainly and looks again, and
an answer that still ends there says what was done and that nothing changed. Nothing here is an app, a site
or a coordinate.
"""

from typing import Final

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


def answer(member: str) -> str:
    """The final sentence when the task ends right after a step that changed nothing."""
    did = PAST.get(member, "did that")
    return f"I {did} but nothing changed."


__all__ = ["NOTE", "NOT_ENDED", "PAST", "answer"]
