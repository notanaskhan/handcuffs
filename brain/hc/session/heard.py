"""Phase A (ADR 0081): the user's own words for the running task -> GateContext.asked.

`hear(session, task, new=True)` at the start of a task (hc.session.run_once.run_turn) and `hear(session,
*follow_ups)` when the computer-use loop takes follow-ups (hc.cu.loop) recompute `asked` from every word the
user
said for this task (hc.safety.asked.facts, pure). A registered gate-context store site
(tests/guardrails/action_paths.py FED_STORE_SITES): only `replace(session.ctx, asked=...)`, nothing else
changes. Model text and screen text never reach it: only the task text and the user's follow-ups do.
"""

from dataclasses import replace
from typing import TYPE_CHECKING

from hc.safety.asked import facts

if TYPE_CHECKING:
    from hc.session.session import Session


def hear(session: Session, *texts: str, new: bool = False) -> None:
    session.heard = [*([] if new else session.heard), *(t for t in texts if isinstance(t, str))]
    session.ctx = replace(session.ctx, asked=facts(tuple(session.heard)))


__all__ = ["hear"]
