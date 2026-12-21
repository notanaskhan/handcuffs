"""The `hc run --live` undo offer (F063, docs/sprints/F063.md § 0.3, Rev 2 V6/V11/V12; ADR 0059).

After the task's turn, while the run is armed, the run offers to take back the agent's newest change on its
terminal: the run's Prompter (the F183 card's TerminalPrompter: stdin's own controlling terminal, foreground,
type-ahead flushed; a fake in tests). Only exactly `undo` + Return undoes; anything else, end of input, no
terminal or TIMEOUT_S without an answer ends the offer, and so does any undo that didn't take its change
back. After an undo it offers the next change (LIFO), at
most the journal's per-agent cap. A newest change that can't be undone (uncertain, blocked) is explained once
on the terminal instead of offered. `armed` is checked before every offer and again right before every undo
(V6).
The caller runs this as a task the run's StopSwitch tracks, so a stop cancels it at once.
"""

import asyncio
from collections.abc import Callable
from typing import Any, Protocol

from hc.act import undo
from hc.act.undo import PER_AGENT_CAP
from hc.session import undo_step
from hc.session import undo_text as ut
from hc.session.confirm_types import TIMEOUT_S, Answer, AsyncClock
from hc.session.observe_once import REPLY_GRACE_S
from hc.session.run_once import TurnIO
from hc.session.session import Session

EXPLAINED = frozenset({undo.UNSURE, undo.BLOCKED_CAUSE})


class LinePrompter(Protocol):
    """The terminal side of a Prompter the offer uses: a line for a fixed card (no ConfirmRequest: the offer
    is not a gate card, so `request` is None; only `hc run`'s TerminalPrompter, which ignores it, is passed)
    and a best-effort notice."""

    async def ask(self, show: Callable[[int], str], request: Any) -> Answer: ...

    def notice(self, line: str) -> None: ...


async def offer(session: Session, io: TurnIO, prompter: LinePrompter, *, armed: Callable[[], bool],
                clock: AsyncClock, grace_s: float = REPLY_GRACE_S,
                timeout_s: float = TIMEOUT_S) -> None:  # fmt: skip
    acts = session.acts
    if acts is None:
        return
    agent, app = session.agent, session.target.name
    for _ in range(PER_AGENT_CAP):
        if session.stopped or not _live_now(armed):
            return
        picked = undo.pick(acts.journal, str(agent.id))
        if isinstance(picked, undo.Refusal):
            if picked.cause in EXPLAINED:
                prompter.notice(ut.line(picked.cause, agent.name, app, 0))
            return
        card = ut.offer_card(agent.name, app, undo.shown_count(picked.new_text))
        answer = await _ask(prompter, card, clock, timeout_s)
        if answer != ut.PROMPT_ANSWER or session.stopped or not _live_now(armed):
            return
        done = await undo_step.undo_last(session, io, grace_s=grace_s)
        if done.cause != ut.UNDONE:
            return  # evaluator MEDIUM 3: a change that wasn't taken back is never offered again


async def _ask(prompter: LinePrompter, card: str, clock: AsyncClock, timeout_s: float) -> object:
    asking = asyncio.ensure_future(prompter.ask(lambda _columns: card, None))
    timer = asyncio.ensure_future(clock.sleep(timeout_s))
    try:
        await asyncio.wait({asking, timer}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in (asking, timer):
            if not task.done():
                task.cancel()
        await asyncio.gather(asking, timer, return_exceptions=True)
    if asking.cancelled() or asking.exception() is not None:
        return None
    return asking.result()


def _live_now(armed: Callable[[], bool]) -> bool:
    try:
        return armed() is True
    except Exception:
        return False
