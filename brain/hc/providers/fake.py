"""FakeProvider: a scripted stream for tests and benchmarks (no network, no model)."""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from dataclasses import dataclass

from hc.providers.base import Chunk, ProviderError, ProviderRequest
from hc.telemetry.usage import Usage


@dataclass(frozen=True, slots=True)
class Text:
    text: str
    delay_s: float = 0.0


@dataclass(frozen=True, slots=True)
class Duplicate:
    seq: int  # re-send an earlier chunk with the same seq (F011 dedupes it)


@dataclass(frozen=True, slots=True)
class Malformed:
    text: str  # arrives as a chunk; the parser (F010) turns it into a ParseError


@dataclass(frozen=True, slots=True)
class Report:
    usage: Usage  # arrives as an empty chunk carrying provider-reported usage (F116)


@dataclass(frozen=True, slots=True)
class Stall:
    pass  # never yields again until cancelled


@dataclass(frozen=True, slots=True)
class Fail:
    message: str


Step = Text | Duplicate | Malformed | Report | Stall | Fail


class FakeProvider:
    def __init__(
        self,
        script: Sequence[Step],
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        name: str = "fake",
        url_hash: str | None = None,  # F089: a route to bind vision verdicts to (None: images refused)
    ) -> None:
        sent = 0
        for step in script:
            if isinstance(step, Duplicate) and not 0 <= step.seq < sent:
                raise ValueError(f"Duplicate({step.seq}) refers to a chunk that hasn't been sent yet")
            if isinstance(step, Text | Malformed | Report):
                sent += 1
        self.script = tuple(script)
        self.name = name
        self.url_hash = url_hash
        self.pulls = 0
        self.closed = False
        self._sleep = sleep

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        sent: list[Chunk] = []
        try:
            for step in self.script:
                if isinstance(step, Text | Malformed):
                    if isinstance(step, Text) and step.delay_s:
                        await self._sleep(step.delay_s)
                    chunk = Chunk(len(sent), step.text)
                    sent.append(chunk)
                    self.pulls += 1
                    yield chunk
                elif isinstance(step, Report):
                    chunk = Chunk(len(sent), "", usage=step.usage)
                    sent.append(chunk)
                    self.pulls += 1
                    yield chunk
                elif isinstance(step, Duplicate):
                    self.pulls += 1
                    yield sent[step.seq]
                elif isinstance(step, Stall):
                    await asyncio.Event().wait()
                else:
                    raise ProviderError(step.message)
        finally:
            self.closed = True
