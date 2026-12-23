"""The act outbox (F049, F048 security note): the server writes an `act` (and, since F053, a
`bring_forward`) only if it is one the dispatcher built in this session, and only once.

`put` is called only by `Dispatcher._ready` (guardrail tests/guardrails/act_send.py), right after the Act
was built from its GateTicket. `take` (BrainServer.send) removes it on a byte-identical match of the
canonical dump; anything else is refused and nothing is written. `clear` runs on stop (ActSender.halt) and
on disconnect, so an Act built and never sent can never go out later.
"""

from hc.wire.codec import Message, dump

CAPACITY = 16
TYPES = frozenset({"act", "bring_forward", "input"})  # F053, vision-core: each carries a gate ticket


class ActOutbox:
    def __init__(self) -> None:
        self._items: dict[str, str] = {}  # message id -> canonical dump

    def __len__(self) -> int:
        return len(self._items)

    def put(self, act: Message) -> None:
        if act.type not in TYPES:
            raise TypeError("only an act, a bring_forward or an input goes in the outbox")
        if len(self._items) >= CAPACITY:
            raise ValueError("outbox full")  # the dispatcher denies (gate.ticket_refused)
        self._items[act.id] = dump(act)

    def take(self, message: Message) -> bool:
        """True and removed iff `message` is exactly an outbox message (act or bring_forward)."""
        if message.type not in TYPES:
            return False
        stored = self._items.get(message.id)
        if stored is None or stored != dump(message):
            return False
        del self._items[message.id]
        return True

    def discard(self, act: Message) -> None:
        self._items.pop(act.id, None)

    def clear(self) -> None:
        self._items.clear()
