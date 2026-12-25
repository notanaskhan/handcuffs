"""The computer-use provider interface (design note § 9): one small Protocol every adapter implements, so the
loop, the gate, the client and the coordinates never change per provider.

- `new_history(system, task)` opens one task's conversation. History is the provider's own and opaque to the
  loop (its message format, caching marks and pruning).
- `step(history, content)` sends the next user turn (`CuContent`: the task text, AX context and screenshot,
  or the results of the last batch) and returns the model's `CuTurn`: its tool calls in order, its text,
  why it stopped, and usage. The adapter appends both sides to `history`.

Anthropic is the first adapter (`anthropic_cu`); OpenAI's, Google's and local computer-use models come later
as adapters that map their own action names onto the same tool-call dicts.
"""

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class CuImage:
    media_type: str  # "image/jpeg" | "image/png"
    data: str = field(repr=False)  # base64


@dataclass(frozen=True, slots=True)
class CuResult:
    """The answer to one tool call: text and/or an image, or an error."""

    tool_id: str
    toolset: str | None  # "computer" for toolset members (echoed, per the docs), None for our extras
    text: str | None = None
    image: CuImage | None = None
    is_error: bool = False


@dataclass(frozen=True, slots=True)
class CuContent:
    """One user turn: the opening (text + context + screenshot) or a batch's results (+ context)."""

    results: tuple[CuResult, ...] = ()
    text: str | None = None  # the task (opening) or a fixed note
    image: CuImage | None = None  # the opening screenshot


@dataclass(frozen=True, slots=True)
class CuUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0
    cache_write: int = 0


@dataclass(frozen=True, slots=True)
class CuTurn:
    calls: tuple[dict[str, Any], ...]  # tool_use blocks: {"id", "name", "toolset_name"?, "input"}, in order
    text: str = ""
    stop_reason: str = "end_turn"  # end_turn | tool_use | max_tokens | refusal | pause_turn
    usage: CuUsage = CuUsage()
    model_ms: float = 0.0
    first_call_ms: float = 0.0  # Release 2, streamed: model call -> first tool call complete (0: none)


class CuHistory(Protocol):
    """Opaque to the loop."""


class CuProvider(Protocol):
    name: str
    model: str

    def new_history(self, system: str) -> Any: ...

    async def step(self, history: Any, content: CuContent) -> CuTurn: ...
