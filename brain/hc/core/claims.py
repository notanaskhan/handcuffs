"""App claims: one agent per app at a time, keyed by bundle id (CLAUDE.md: claims on every action path)."""

import threading

from hc.core.refs import AgentRef, AppRef, require


class ClaimError(Exception):
    """A claim operation that isn't allowed (e.g. releasing another agent's app)."""


class ClaimConflict(ClaimError):
    def __init__(self, bundle_id: str, holder: AgentRef) -> None:
        super().__init__(f"{bundle_id} is claimed by {holder.name} ({holder.id})")
        self.bundle_id = bundle_id
        self.holder = holder


class ClaimRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._held: dict[str, AgentRef] = {}

    def claim(self, agent: AgentRef, app: AppRef) -> None:
        require(agent, AgentRef, "agent")
        require(app, AppRef, "app")
        with self._lock:
            holder = self._held.get(app.bundle_id)
            if holder is not None and holder.id != agent.id:
                raise ClaimConflict(app.bundle_id, holder)
            self._held[app.bundle_id] = agent

    def release(self, agent: AgentRef, bundle_id: str) -> None:
        require(agent, AgentRef, "agent")
        require(bundle_id, str, "bundle_id")
        with self._lock:
            holder = self._held.get(bundle_id)
            if holder is None:
                return
            if holder.id != agent.id:
                raise ClaimError(f"{agent.name} ({agent.id}) can't release {bundle_id}: held by {holder.id}")
            del self._held[bundle_id]

    def release_agent(self, agent: AgentRef) -> list[str]:
        require(agent, AgentRef, "agent")
        with self._lock:
            mine = [b for b, holder in self._held.items() if holder.id == agent.id]
            for bundle_id in mine:
                del self._held[bundle_id]
            return mine

    def release_all(self) -> list[str]:
        with self._lock:
            released = list(self._held)
            self._held.clear()
            return released

    def holder(self, bundle_id: str) -> AgentRef | None:
        with self._lock:
            return self._held.get(bundle_id)

    def claims(self) -> dict[str, AgentRef]:
        with self._lock:
            return dict(self._held)
