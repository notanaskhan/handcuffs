"""Streaming speech-to-text: the provider-agnostic interface (ADR 0088).

A `StreamingStt` opens one `SpeechStream` per listening stretch: 16 kHz mono PCM16 goes in (`send`), turn
events come out (`events`). Deepgram Flux (`hc.providers.stt_flux`) is the first provider; another one
(AssemblyAI) plugs in behind the same two protocols.

Events are closed kinds, provider-neutral:
- `partial`: the turn's running transcript (Flux `Update` / `StartOfTurn` with text);
- `eager`: a likely end of turn (Flux `EagerEndOfTurn`): a stable partial, a hint for early start only;
- `resumed`: the speaker went on after an `eager` (Flux `TurnResumed`): the hint is withdrawn;
- `final`: the turn ended (Flux `EndOfTurn`): its final transcript;
- `error`: the provider failed; the stream is finished. The caller falls back to on-device speech.

The transcript is the user's speech, untrusted: no type here has a repr or str that holds its text, and
nothing here logs, stores or acts on it. Audio is never kept past `send`.
"""

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from hc.providers.base import ProviderError

__all__ = ["EVENT_KINDS", "SpeechStream", "StreamEvent", "StreamFailed", "StreamingStt"]

EventKind = Literal["partial", "eager", "resumed", "final", "error"]
EVENT_KINDS: frozenset[str] = frozenset({"partial", "eager", "resumed", "final", "error"})


@dataclass(frozen=True, slots=True)
class StreamEvent:
    kind: EventKind
    text: str = field(default="", repr=False)
    turn: int = 0

    def __post_init__(self) -> None:
        if self.kind not in EVENT_KINDS:
            raise ValueError("unknown stream event kind")
        if type(self.text) is not str or type(self.turn) is not int or self.turn < 0:
            raise TypeError("bad stream event")

    def __repr__(self) -> str:
        return f"StreamEvent({self.kind}, {len(self.text)} chars, turn {self.turn})"  # never the transcript


class StreamFailed(ProviderError):
    """The stream could not open or broke. Fixed messages only: never a key, URL, header or transcript."""


class SpeechStream(Protocol):
    async def send(self, pcm16: bytes) -> None: ...

    async def end_turn(self) -> None:
        """Ask the provider to end the current turn now (the client's pause ended the utterance)."""
        ...

    def events(self) -> AsyncIterator[StreamEvent]: ...

    async def close(self) -> None: ...


class StreamingStt(Protocol):
    name: str
    leaves_mac: bool  # the adapter's own view, from its own config

    async def start(self, *, keyterms: Sequence[str]) -> SpeechStream: ...
