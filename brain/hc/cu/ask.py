"""v0.2 (voice suite O, "which Jordan"): `ask_user {question, choices?}`, the model's way to ask the
user to choose when the task is ambiguous. Not an action: never gated, posts nothing. Honoured only as the
reply's only call; the task then ends as an `ask` (hc.session.run_loop): the app shows and speaks the
question, and the user's next words within the carry window continue the task with this one as context
(task-stream carry). The question is model text: escaped and capped here, display and speech only.
"""

from typing import Any

from hc.core.printable import safe_text
from hc.providers.computer_use import CuResult

NAME = "ask_user"
QUESTION_MAX = 160
CHOICES_MAX = 4
CHOICE_MAX = 60
NOT_ALONE = "Error: ask_user must be the only call in a reply."


def is_ask(call: dict[str, Any]) -> bool:
    return call.get("name") == NAME and call.get("toolset_name") is None


def question(call: dict[str, Any]) -> str | None:
    """The question with its choices as one line ("Which Jordan? Jordan Lee, or Jordan Park."), or None."""
    data = call.get("input")
    if not isinstance(data, dict) or not isinstance(data.get("question"), str):
        return None
    asked = safe_text(" ".join(data["question"].split()), QUESTION_MAX).strip()
    if not asked:
        return None
    raw = data.get("choices")
    picks = [safe_text(" ".join(c.split()), CHOICE_MAX).strip() for c in raw[:CHOICES_MAX]
             if isinstance(c, str)] if isinstance(raw, list) else []  # fmt: skip
    picks = [c for c in picks if c]
    if not picks:
        return asked
    listed = ", ".join(picks[:-1]) + (", or " if len(picks) > 1 else "") + picks[-1]
    return f"{asked} {listed}."


def refused(call: dict[str, Any]) -> CuResult:
    return CuResult(str(call.get("id", "")), None, text=NOT_ALONE, is_error=True)
