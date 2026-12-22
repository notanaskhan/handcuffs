"""F068 the planner turn loop (docs/sprints/F068.md): what one planner line or one ended turn means for the
task, the step budget, the next turn's fixed note and the `ask` answer.

The loop runs in Live only (`looping`): Rehearsal posts nothing, so a second look would show the same screen.
- `line_end`, after a line went through `Session.submit` (the gate decided it first, always): `say` is shown
  and the turn goes on; `done` / `fail` / `ask` finish the turn (`Finish`); `look` / `find` end it (`Again`).
  A gate-denied line ends the same way, but its text is never shown.
- The step budget: every submitted input-verb action is a step (each launch too, F193); a planner turn that
  submitted none counts as one, so a planner that only says or looks still ends. At `max_steps` the turn
  stops before its next step (`Capped`).
- `again_note` is integers only. `answered` appends the user's answer to the task (TRANSCRIPT: the user's
  words); the model's question never goes back into a prompt (`ANSWER_NOTE` is fixed text).
Model text (the say / ask / done / fail text) is shown escaped and capped (`shown`), never in a record, span
or log.
"""

from dataclasses import dataclass
from typing import Any

from hc.act.dispatcher import Dispatched
from hc.core.action import Action, Verb
from hc.core.printable import safe_text
from hc.prompts.planner import TASK_MAX
from hc.safety.gate import Mode

MAX_STEPS = 30
SAID_MAX = 200
FINISH = frozenset({Verb.DONE, Verb.FAIL, Verb.ASK})
LOOK_AGAIN = frozenset({Verb.LOOK, Verb.FIND})
ANSWER_PREFIX = "\nMy answer to your question: "
ANSWER_NOTE = (
    "You asked the user a question; their answer is now the last line of TRANSCRIPT. The screen below is a "
    "fresh look. Plan what is left."
)


@dataclass(frozen=True, slots=True)
class Again:
    """The turn ended (its stream, or a look / find) and the task goes on: plan the next turn. web-act: `ran`
    lines went through the session; `noise` lines were prose, markup or parse errors."""

    ran: int = 0
    noise: int = 0


@dataclass(frozen=True, slots=True)
class Finish:
    """`done`, `fail` or `ask`: the turn ends here. `text` is None when the gate denied the line."""

    verb: Verb
    text: str | None


@dataclass(frozen=True, slots=True)
class Capped:
    """The step cap was reached before the turn's next step."""


def looping(session: Any, settings: Any) -> bool:
    """Whether the turn just run plans again: the loop is on and this turn ran in Live."""
    return settings.loop is True and session.ctx.mode is Mode.LIVE


def shown(said: str) -> str:
    return f'"{safe_text(said, SAID_MAX)}"'


def line_end(io: Any, tag: str, action: Action, done: Dispatched) -> Again | Finish | None:
    """After one submitted line of a looping turn: None (the turn goes on), `Finish` or `Again`."""
    said = _text(action, done)
    if action.verb is Verb.SAY:
        if said is not None:
            io.out(f"{tag} says: {shown(said)}")
        return None
    if action.verb in FINISH:
        return Finish(action.verb, said)
    if action.verb in LOOK_AGAIN:
        return Again()
    return None


def _text(action: Action, done: Dispatched) -> str | None:
    if done.event == "denied":
        return None
    value = action.args.get("text")
    return value if isinstance(value, str) and value.strip() else None


def again_note(ran: int, done: int, left: int) -> str:
    """The next turn's one fixed note: integers only."""
    for value in (ran, done, left):
        if type(value) is not int or value < 0:
            raise ValueError("again_note takes non-negative integers")
    return (
        f"Your previous turn ran {ran} step(s); {done} step(s) of this task are checked done so far. The "
        f"screen below is a fresh look. {left} step(s) left. Continue the task, or write done when it is "
        "complete."
    )


def answered(task: str, answer: str) -> str:
    """The task with the user's answer appended (user text), capped to stay within TASK_MAX."""
    room = TASK_MAX - len(task) - len(ANSWER_PREFIX)
    clean = " ".join(answer.split())
    if room <= 0:
        return task
    return task + ANSWER_PREFIX + (clean if len(clean) <= room else clean[: room - 1] + "…")


async def wait_for_answer(io: Any, question: str) -> str | None:
    """The user's answer through the run's channel, or None (no channel, or no usable answer)."""
    if io.ask is None:
        return None
    got = await io.ask(safe_text(question, SAID_MAX))
    return got if isinstance(got, str) and got.strip() else None
