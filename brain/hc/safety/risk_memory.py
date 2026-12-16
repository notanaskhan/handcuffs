"""Per-turn sequence memory for the risk stage (F045): what each agent did earlier in its current turn.

Keyed by agent id, holding one live turn per agent: an action from a new turn replaces that agent's state.
`turn is None` is its own key and is never reset by time, so it can only over-confirm. At most
MEMORY_AGENTS agents (least recently used goes first) and MEMORY_ACTIONS recent entries per agent. Only
booleans are stored, never screen text or typed text. "Select-all seen" is sticky for the whole turn.

Thread-safe (one lock); the stage is sync, so decisions on one event loop never interleave inside it.
"""

import threading
from collections import OrderedDict, deque
from dataclasses import dataclass, field

from hc.core.ids import AgentId, TurnId

MEMORY_ACTIONS = 20
MEMORY_AGENTS = 64


@dataclass(frozen=True, slots=True)
class Seen:
    """What one action did, as flags only."""

    select_all: bool
    erase: bool


@dataclass(slots=True)
class _TurnState:
    turn: TurnId | None
    select_all: bool = False
    recent: deque[Seen] = field(default_factory=lambda: deque(maxlen=MEMORY_ACTIONS))


class RiskMemory:
    __slots__ = ("_agents", "_lock")

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._agents: OrderedDict[AgentId, _TurnState] = OrderedDict()

    def record(self, agent: AgentId, turn: TurnId | None, seen: Seen) -> bool:
        """Record one action; return whether a select-all came earlier in this agent's turn."""
        with self._lock:
            state = self._agents.get(agent)
            if state is None or state.turn != turn:
                state = _TurnState(turn)
                self._agents[agent] = state
            self._agents.move_to_end(agent)
            while len(self._agents) > MEMORY_AGENTS:
                self._agents.popitem(last=False)
            before = state.select_all
            state.recent.append(seen)
            state.select_all = before or seen.select_all
            return before

    def agent_count(self) -> int:
        with self._lock:
            return len(self._agents)

    def recent_len(self, agent: AgentId) -> int:
        with self._lock:
            state = self._agents.get(agent)
            return 0 if state is None else len(state.recent)

    def snapshot(self) -> list[tuple[bool, bool]]:
        """Every stored entry as (select_all, erase), for tests and debugging."""
        with self._lock:
            return [(s.select_all, s.erase) for st in self._agents.values() for s in st.recent]
