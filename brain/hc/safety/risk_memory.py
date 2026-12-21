"""Per-turn sequence memory for the risk stage (F045): what each agent did earlier in its turn.

Each agent has two separate slots: one for its live turn and one for actions with no turn
(`turn is None`). An action from a new turn replaces only the live-turn slot. The no-turn slot is never
replaced or reset by a turn change, so it can only over-confirm. Actions with and without a turn never
overwrite each other's state. At most MEMORY_AGENTS agents (the least recently used goes first, both
slots with it) and MEMORY_ACTIONS recent entries per slot. Only booleans are stored, never screen text or
typed text. "Selection seen" (a select-all or an extended selection) stays set for the rest of the turn.

Thread-safe (one lock). The stage is sync, so decisions on one event loop never interleave inside it.
"""

import threading
from collections import OrderedDict, deque
from dataclasses import dataclass, field

from hc.core.ids import AgentId, TurnId
from hc.safety.intent import MODIFIERS, normalise_combo

MEMORY_ACTIONS = 20
MEMORY_AGENTS = 64
_SELECT_ALL = frozenset({"cmd", "a"})
_ERASE_KEYS = frozenset({"delete", "forwarddelete"})
_SELECT_NAV = frozenset({"up", "down", "left", "right", "home", "end", "pageup", "pagedown"})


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


@dataclass(slots=True)
class _AgentSlots:
    live: _TurnState | None = None  # the agent's current turn
    no_turn: _TurnState | None = None  # actions without a turn; never replaced by a turn change


class RiskMemory:
    __slots__ = ("_agents", "_lock")

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._agents: OrderedDict[AgentId, _AgentSlots] = OrderedDict()

    def record(self, agent: AgentId, turn: TurnId | None, seen: Seen) -> bool:
        """Record one action. Return whether a selection came earlier in the same slot."""
        with self._lock:
            slots = self._agents.get(agent)
            if slots is None:
                slots = _AgentSlots()
                self._agents[agent] = slots
            self._agents.move_to_end(agent)
            while len(self._agents) > MEMORY_AGENTS:
                self._agents.popitem(last=False)
            if turn is None:
                if slots.no_turn is None:
                    slots.no_turn = _TurnState(None)
                state = slots.no_turn
            else:
                if slots.live is None or slots.live.turn != turn:
                    slots.live = _TurnState(turn)
                state = slots.live
            before = state.select_all
            state.recent.append(seen)
            state.select_all = before or seen.select_all
            return before

    def agent_count(self) -> int:
        with self._lock:
            return len(self._agents)

    def recent_len(self, agent: AgentId) -> int:
        """Recent entries for an agent, across both slots."""
        with self._lock:
            slots = self._agents.get(agent)
            if slots is None:
                return 0
            return sum(len(s.recent) for s in (slots.live, slots.no_turn) if s is not None)

    def snapshot(self) -> list[tuple[bool, bool]]:
        """Every stored entry as (select_all, erase), for tests and debugging."""
        with self._lock:
            states = [s for a in self._agents.values() for s in (a.live, a.no_turn) if s is not None]
            return [(e.select_all, e.erase) for s in states for e in s.recent]


def erases(combo: object) -> bool:
    """Whether a keys combo erases or types over a selection (an unparseable one counts)."""
    if not isinstance(combo, str) or len(combo) > 200:
        return True
    pressed = normalise_combo(combo)
    if pressed is None:
        return True
    mods, main = pressed & MODIFIERS, pressed - MODIFIERS
    if main & _ERASE_KEYS or (len(main) == 1 and "cmd" in mods and main & {"x", "v"}):
        return True
    if len(main) == 1 and not mods & {"cmd", "ctrl", "alt"}:
        key = next(iter(main))
        return len(key) == 1 or key in ("space", "return")  # typing over the selection replaces it
    return False


def selects(pressed: frozenset[str] | None) -> bool:
    """cmd+a, or shift with one navigation key (extending a selection), whatever other modifiers."""
    if pressed is None:
        return False
    main = pressed - MODIFIERS
    return pressed == _SELECT_ALL or ("shift" in pressed and len(main) == 1 and main <= _SELECT_NAV)
