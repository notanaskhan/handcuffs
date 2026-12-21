"""The character cursor's per-agent state (F069, docs/sprints/F069.md § 3.1-3.2; ADR 0049).

The wire `overlay` carries an agent's whole overlay at once (cursor and notice), so one state per agent keeps
the two together: a cursor move keeps F053's bring-forward notice, and a notice keeps the cursor where it is.
`cursor_point` is the centre of a frame in AX global space (the observation's), clamped to the schema.
Pure: no I/O, no clock. The messages themselves are built by `hc.act.bring_forward.overlay_message`.
"""

from dataclasses import dataclass, field

from hc.wire.common import Point

COORD_MAX = 1_000_000  # the schema's point bound


def cursor_point(frame: tuple[int, int, int, int] | None) -> Point | None:
    """The frame's centre, or None for no frame."""
    if frame is None:
        return None
    x, y, w, h = frame
    return Point(x=_clamp(x + max(0, w) // 2), y=_clamp(y + max(0, h) // 2))


def _clamp(value: int) -> int:
    return max(-COORD_MAX, min(COORD_MAX, value))


@dataclass(frozen=True)
class AgentOverlay:
    cursor: Point | None = None  # None: hidden
    notice: str | None = None
    last: Point | None = None  # the last point moved to, even if hidden since (rule (c))


@dataclass
class OverlayState:
    """One `AgentOverlay` per agent id. Each method returns the agent's full state after the change."""

    agents: dict[str, AgentOverlay] = field(default_factory=dict)

    def of(self, agent: str) -> AgentOverlay:
        return self.agents.get(agent, AgentOverlay())

    def moved(self, agent: str, point: Point) -> AgentOverlay:
        return self._set(agent, AgentOverlay(point, self.of(agent).notice, point))

    def noticed(self, agent: str, notice: str | None) -> AgentOverlay:
        now = self.of(agent)
        return self._set(agent, AgentOverlay(now.cursor, notice, now.last))

    def hidden(self, agent: str) -> AgentOverlay:
        now = self.of(agent)
        return self._set(agent, AgentOverlay(None, now.notice, now.last))

    def _set(self, agent: str, state: AgentOverlay) -> AgentOverlay:
        self.agents[agent] = state
        return state
