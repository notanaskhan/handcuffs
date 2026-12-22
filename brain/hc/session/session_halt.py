"""`Session.halt()`'s body (F034), moved out of session.py (F193 § 2). Synchronous, never awaits: latch and
wake first, then revoke the tickets, then release and clear. Each step after the latch runs on its own: one
failing never skips the next (F034 security review)."""

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hc.session.session import Session

log = logging.getLogger("hc.session")


def halt(session: Session, revoke: Callable[[], None]) -> None:
    """`revoke`: the session's dispatcher's `revoke_tickets` (only the Session touches its dispatcher)."""
    session._halted = True
    session._unheld.set()  # hold waiters wake, see the stop and are refused
    acts = session.acts
    steps = (
        revoke,
        session.release_claims,  # F193 D11: every app this task claimed
        session.resolver.clear,
        session.barrier.reset,
        *((acts.halt,) if acts is not None else ()),  # F049: unsent acts dropped, waits end
    )
    for step in steps:
        try:
            step()
        except Exception as err:
            log.warning("halt: a step raised %s", type(err).__name__)
    session._turn_pid = None
