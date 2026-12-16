"""App claims: one agent per app at a time, keyed by bundle id (CLAUDE.md: claims on every action path).

Lives in core so the gate (safety) can read it; safety may not import agents (plan.md section 2.1).
Keys are casefolded bundle ids (F041), so com.apple.Notes and com.apple.notes are one claim; the stored
Claim.app keeps the original case for display. Conflict/claim error messages name the holder: they stay
inside the registry's callers and must never reach gate reasons.
"""

import re
import threading
from dataclasses import dataclass

from hc.core.refs import AgentRef, AppRef, require

_BUNDLE_ID = re.compile(r"[A-Za-z0-9.-]{1,255}")


class ClaimError(Exception):
    """A claim operation that isn't allowed (e.g. releasing another agent's app)."""


class ClaimConflict(ClaimError):
    def __init__(self, bundle_id: str, holder: AgentRef) -> None:
        super().__init__(f"{bundle_id} is claimed by {holder.name!r} ({holder.id})")
        self.bundle_id = bundle_id
        self.holder = holder


@dataclass(frozen=True, slots=True)
class Claim:
    agent: AgentRef
    app: AppRef


def _key(value: object) -> str:
    """The registry key for a bundle id: validated, then casefolded."""
    require(value, str, "bundle_id")
    assert isinstance(value, str)
    if not _BUNDLE_ID.fullmatch(value):
        raise ValueError(
            f"expected a bundle id like com.apple.Notes, got {value!r} (claims never use display names)"
        )
    return value.casefold()


class ClaimRegistry:
    __slots__ = ("_held", "_lock")  # no instance attributes can be swapped in (e.g. a fake holder())

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._held: dict[str, Claim] = {}

    def claim(self, agent: AgentRef, app: AppRef) -> None:
        """Claim an app. Re-claiming by the same agent id updates the stored app (e.g. a new pid)."""
        require(agent, AgentRef, "agent")
        require(app, AppRef, "app")
        key = _key(app.bundle_id)
        with self._lock:
            current = self._held.get(key)
            if current is not None and current.agent.id != agent.id:
                raise ClaimConflict(app.bundle_id, current.agent)
            self._held[key] = Claim(agent, app)

    def release(self, agent: AgentRef, bundle_id: str) -> bool:
        """Release an app this agent holds. False if it was free; ClaimError if someone else holds it."""
        require(agent, AgentRef, "agent")
        key = _key(bundle_id)
        with self._lock:
            current = self._held.get(key)
            if current is None:
                return False
            if current.agent.id != agent.id:
                raise ClaimError(
                    f"{agent.name!r} ({agent.id}) can't release {key}: held by {current.agent.id}"
                )
            del self._held[key]
            return True

    def release_agent(self, agent: AgentRef) -> list[str]:
        """Release every app this agent holds; returns the (casefolded) keys."""
        require(agent, AgentRef, "agent")
        with self._lock:
            mine = [b for b, claim in self._held.items() if claim.agent.id == agent.id]
            for bundle_id in mine:
                del self._held[bundle_id]
            return mine

    def release_all(self) -> list[str]:
        with self._lock:
            released = list(self._held)
            self._held.clear()
            return released

    def holder(self, bundle_id: str) -> AgentRef | None:
        key = _key(bundle_id)
        with self._lock:
            claim = self._held.get(key)
            return claim.agent if claim else None

    def claimed_app(self, bundle_id: str) -> AppRef | None:
        key = _key(bundle_id)
        with self._lock:
            claim = self._held.get(key)
            return claim.app if claim else None

    def claims(self) -> dict[str, Claim]:
        """A copy keyed by casefolded bundle id. Display Claim.app.bundle_id, never the key."""
        with self._lock:
            return dict(self._held)
