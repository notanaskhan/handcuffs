"""The undo command's fixed lines and offer card (F063, docs/sprints/F063.md § 4, Rev 2 V1/V4/V11/V12).

Persona-free, never the typed text (counts only, in code points), never a keyboard shortcut: undo is the
agent's own (spec US-10). Names go through `run_text.who` (escaped and capped).
"""

from hc.act import undo
from hc.session import run_text as text

UNDONE, NOT_DONE, MAYBE, ASKS, STOPPED = "undone", "not_done", "maybe", "asks", "stopped"
PROMPT_ANSWER = b"undo\n"

_LINES = {
    UNDONE: "undone: removed the {n} characters it typed",
    undo.NOTHING: "nothing to undo: it hasn't typed anything here that it can take back",
    undo.UNSURE: "can't undo: it isn't sure where its last change landed, so it won't guess",
    undo.BLOCKED_CAUSE: "can't undo: keys were pressed in the app after it typed, "
    "so the text may not be its own",
    undo.APP_CHANGED: "can't undo: the app was closed or restarted since it typed",
    undo.FIELD_GONE: "can't undo: it can't find the field it typed in",
    undo.CHANGED: "can't undo: the text it typed has changed since, so it was left as it is",
    undo.UNREACHABLE: "can't undo: the app isn't on screen",
    undo.MOVED_ON: "can't undo: it changed something else meanwhile; nothing was changed",
    NOT_DONE: "not undone: nothing was changed",
    MAYBE: "undo may have happened (couldn't check); it won't try again",
    ASKS: "not undone: the safety check wants to ask first, and undo never asks; nothing was changed",
}
CAUSES = frozenset(_LINES) | {STOPPED}
shown_count = undo.shown_count  # what the user is told: code points (Rev 2 V12)


def line(cause: str, agent: str, app: str, n: int) -> str:
    return f"{text.who(agent, app)} {_LINES[cause].format(n=int(n))}"


def offer_card(agent: str, app: str, n: int) -> str:
    return (f'undo: type "undo" and press Return to remove the {int(n)} characters {text.who(agent, app)} '
            "typed; press Return to finish")  # fmt: skip
