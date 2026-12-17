"""DecisionCall: one decisions-model call's ids, names and counts, for the running estimate (F151).

ModelDecider fills one while it streams and hands it to its `on_call` sink before the first chunk; session
code prices it later, after the gate has returned. Filling it is plain
attribute writes: no I/O, no pricing, no await, so the gate's 400 ms check pays nothing for it. It never
holds text: no question, target, utterance, prompt or answer, only lengths, ids and names.
"""

from collections.abc import Callable
from dataclasses import dataclass

from hc.core.ids import ActionId, AgentId, TurnId
from hc.providers.base import Chunk


@dataclass(slots=True, kw_only=True, repr=False)
class DecisionCall:
    agent: AgentId
    turn: TurnId
    action: ActionId | None
    app: str  # bundle id
    model: str
    provider: str  # the provider's name
    prompt_chars: int  # len(system) + len(prompt): a length, never the text
    usage: object | None = None  # the last provider-reported usage, as given; the session checks its type
    out_chars: int = 0
    chunks: int = 0
    provider_error: bool = False
    not_sent: bool = False
    done: bool = False

    def see(self, chunk: Chunk) -> None:
        """Usage is assigned (the last one wins); text counts once per seq, in order."""
        if chunk.usage is not None:
            self.usage = chunk.usage
        if chunk.seq == self.chunks:
            self.out_chars += len(chunk.text)
            self.chunks += 1

    def __repr__(self) -> str:
        return (f"DecisionCall(model={self.model!r}, chunks={self.chunks}, out_chars={self.out_chars}, "
                f"done={self.done})")  # fmt: skip


CallSink = Callable[[DecisionCall], None]
