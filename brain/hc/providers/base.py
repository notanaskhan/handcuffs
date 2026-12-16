"""Provider interface: stream a model's text for one planner turn (plan.md 2.1)."""

import math
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Protocol

from hc.core.ids import AgentId, TurnId
from hc.core.refs import AppRef, require
from hc.telemetry.timing import PROVIDERS, check_model


class ProviderError(Exception):
    """A provider failed. The message is always scrubbed (no keys, URLs with credentials, or control text)."""


class ProviderTimeout(ProviderError):
    """No first chunk, or no next chunk, within the allowed time."""


@dataclass(frozen=True, slots=True)
class ProviderRequest:
    agent: AgentId
    turn: TurnId
    app: AppRef
    model: str
    system: str
    prompt: str
    max_output_tokens: int

    def __post_init__(self) -> None:
        require(self.agent, AgentId, "agent")
        require(self.turn, TurnId, "turn")
        require(self.app, AppRef, "app")
        check_model(self.model)
        require(self.system, str, "system")
        require(self.prompt, str, "prompt")
        require(self.max_output_tokens, int, "max_output_tokens")
        if self.max_output_tokens < 1:
            raise ValueError("max_output_tokens must be >= 1")


@dataclass(frozen=True, slots=True)
class Chunk:
    seq: int
    text: str


def valid_chunk(chunk: object) -> bool:
    return (
        isinstance(chunk, Chunk) and type(chunk.seq) is int and chunk.seq >= 0 and isinstance(chunk.text, str)
    )


class Provider(Protocol):
    name: str

    def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]: ...


def check_provider(provider: object) -> None:
    name = getattr(provider, "name", None)
    if name not in PROVIDERS:
        raise ValueError(f"provider name must be one of {sorted(PROVIDERS)}")
    if not callable(getattr(provider, "stream", None)):
        raise TypeError("provider must have stream()")


def check_timeout(value: float, field: str) -> None:
    require(value, (int, float), field)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{field} must be a finite number > 0")
