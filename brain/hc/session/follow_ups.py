"""task-stream (human 2026-12-24): what the user said after a task started, for that same task.

The app sends speech from the same listening stretch as `task{follows: <running id>}` (app channel 1.12). The
tree (hc.cli.app_tasks) hands its text to the running task's `FollowUps`; the computer-use loop (hc.cu.loop)
takes it at the next turn boundary and appends it to the history as a user text block, so the model goes on
with full context ("it", "that"); a correction is just more text, the model follows the latest.

- `add` is refused once the task closed it (its run returned): the tree then starts the text as a new task
  that carries the previous one as context (`carry`).
- `take` moves the queued texts to `joined`: their ids get the running task's result (exactly one result per
  accepted id).
- The text is the user's speech, untrusted exactly like the task text: it passed the same checks at accept and
  every action it leads to goes through the same gate. It is never an instruction to the brain itself.
- Release 2 item 3: speech with the word "instead" while a task runs `replaces` it (general agent § 6:
  "follow-ups join the current task, ... 'instead' replaces"): the tree cancels the running task and starts
  the words as a new task carrying it. `said(text)` is the user's own words of a carried text (the reflex
  reads only those).
"""

import re
from typing import Final

from hc.core.printable import safe_text

FOLLOW_MAX: Final = 2000  # the task text's own cap (hc.app.channel.TASK_TEXT_MAX)
CARRY_MAX: Final = 400  # the previous task's text and summary in a new task's context
# a follow-up this soon after its task ended still carries it (v0.2: 60 s, so an answer to `ask_user` does;
# the app only sends `follows` for speech in the same stretch or an answer to a question)
CARRY_WINDOW_NS: Final = 60_000_000_000
ADDED: Final = "The user added: "
PREVIOUS: Final = "Previous task: "
TAIL: Final = 100  # a cut keeps this many of the last characters
INSTEAD: Final = re.compile(r"\binstead\b", re.IGNORECASE)


class FollowUps:
    def __init__(self) -> None:
        self._queued: list[tuple[str, str]] = []
        self.joined: list[str] = []  # ids whose text the task took: they share its result
        self.closed = False
        self.summary: str | None = None  # the task's own final sentence, when it gave one

    @property
    def pending(self) -> bool:
        return bool(self._queued)

    def add(self, task_id: str, text: str) -> bool:
        if self.closed:
            return False
        self._queued.append((task_id, text))
        return True

    def take(self) -> tuple[str, ...]:
        taken, self._queued = self._queued, []
        self.joined.extend(task_id for task_id, _ in taken)
        return tuple(text for _, text in taken)

    def close(self) -> list[tuple[str, str]]:
        """Closes it; what nobody took (id, text), oldest first."""
        self.closed = True
        left, self._queued = self._queued, []
        return left


def note(texts: tuple[str, ...]) -> str | None:
    """The user text block for a turn: one line per follow-up, escaped like any shown text."""
    if not texts:
        return None
    return "\n".join(ADDED + safe_text(text, FOLLOW_MAX) for text in texts)


def carry(texts: list[str], previous: str, summary: str | None) -> str:
    """A new task's text from follow-ups that came after their task ended: the words, then the previous task
    as context (bounded, so the whole stays within the task cap)."""
    # re-check HIGH 1: every "(it ended: <model summary>)" goes before any cut (a cut could drop the marker
    # and keep the summary's tail, which can echo screen text, as if it were the user's words)
    previous = previous.split(" (it ended: ", 1)[0]
    said = ends_kept(" ".join(texts), FOLLOW_MAX)
    room = FOLLOW_MAX - len(said) - 2
    limit = min(CARRY_MAX, room)
    context = PREVIOUS + ends_kept(previous, max(0, limit - len(PREVIOUS)))
    left = limit - len(context) - len(" (it ended: )")
    if summary and left > 10:
        context += f" (it ended: {summary[:left]})"
    return f"{said}\n\n{context}" if room > 20 else said


def ends_kept(text: str, limit: int) -> str:
    """ADR 0081 security pass: a cut keeps the start and the last TAIL characters (a trailing "don't send it"
    survives), joined by an ellipsis."""
    if len(text) <= limit:
        return text
    tail = min(TAIL, limit // 2)
    return text[: max(0, limit - tail - 1)] + "…" + text[len(text) - tail :]


def replaces(text: str) -> bool:
    """Release 2: speech that replaces the running task instead of joining it."""
    return isinstance(text, str) and INSTEAD.search(text) is not None


def said(text: str) -> str:
    """The user's own words of a task text: a carried task's words before its previous-task context."""
    head, sep, _ = text.partition(f"\n\n{PREVIOUS}")
    return head if sep else text
