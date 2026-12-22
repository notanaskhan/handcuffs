"""The session's claims (F041), moved out of session.py (F193 § 2): the target is claimed before the first
decide and released at the task's end; `Session` delegates to these functions. F193 D11: `session.claimed`
(casefolded bundle ids) is every claim this task took; `release_claims` releases them all."""

import contextlib
from typing import TYPE_CHECKING

from hc.core.claims import ClaimConflict, ClaimError
from hc.session import run_text as text
from hc.session.observe_once import Outcome

if TYPE_CHECKING:
    from hc.session.session import Session


def claim_target(session: Session) -> Outcome | None:
    """Claim the target before the first decide; a conflict is a fixed message with no ids."""
    try:
        session.claims.claim(session.agent, session.target)
    except ClaimConflict:
        return Outcome(text.EXIT_CLAIM, stderr=text.CLAIM_CONFLICT)
    session.claimed.add(session.target.bundle_id.casefold())  # F193 D11: every claim this task took
    return None


def release_target(session: Session) -> None:
    with contextlib.suppress(ClaimError):  # held by someone else: not ours to release
        session.claims.release(session.agent, session.target.bundle_id)
    session.claimed.discard(session.target.bundle_id.casefold())


def release_claims(session: Session) -> None:
    """F193 D11: release every app this task claimed (the start target and each app it moved to), never
    `release_agent` (that would also drop the agent's claims outside this task). Never raises."""
    for bundle_id in sorted(session.claimed):
        with contextlib.suppress(ClaimError, ValueError):
            session.claims.release(session.agent, bundle_id)
    session.claimed.clear()


def holds_target(session: Session) -> bool:
    holder = session.claims.holder(session.target.bundle_id)
    return holder is not None and holder.id == session.agent.id
