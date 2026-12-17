"""ModelDecider: a Decider backed by a provider, on F016's stream_turn (F046 rev 2.1).

The request comes only from the injected `request_factory`, which session code builds from
`prompts/decision.py` (the fixed template and fenced data); this module never writes prompt text.

Output is collected and parsed strictly (check.parse_answer). Malformed, raised as MalformedAnswer:
more than MAX_OUTPUT_CHARS characters in all (reading stops at once), a truncated marker (the model hit
its output limit, F085/F086), or chunk seqs that aren't 0, 1, 2, ... (a duplicate or a gap). Empty chunks
add nothing. Provider failures leave as stream_turn's scrubbed ProviderError. The stream is always closed
(aclosing), also on check_decision's timeout and on cancellation.
"""

import contextlib
from collections.abc import Callable

from hc.core.clock import Clock
from hc.core.spans import SpanRecorder
from hc.decide.check import MAX_OUTPUT_CHARS, MalformedAnswer, parse_answer
from hc.decide.question import DecisionQuestion
from hc.decide.verdict import DecisionAnswer
from hc.providers.base import Provider, ProviderRequest, check_provider, check_timeout
from hc.providers.run import stream_turn

STREAM_TIMEOUT_S = 1.0  # stream_turn's own limits; check_decision's shorter timeout normally fires first


class ModelDecider:
    def __init__(
        self,
        provider: Provider,
        request_factory: Callable[[DecisionQuestion], ProviderRequest],
        *,
        clock: Clock,
        timing: SpanRecorder,
        first_chunk_timeout_s: float = STREAM_TIMEOUT_S,
        idle_timeout_s: float = STREAM_TIMEOUT_S,
    ) -> None:
        check_provider(provider)
        if not callable(request_factory):
            raise TypeError("request_factory must be callable")
        check_timeout(first_chunk_timeout_s, "first_chunk_timeout_s")
        check_timeout(idle_timeout_s, "idle_timeout_s")
        self._provider, self._factory = provider, request_factory
        self._clock, self._timing = clock, timing
        self._first_s, self._idle_s = first_chunk_timeout_s, idle_timeout_s

    async def decide(self, question: DecisionQuestion) -> DecisionAnswer:
        request = self._factory(question)
        if type(request) is not ProviderRequest:
            raise TypeError("request_factory must return a ProviderRequest")
        parts: list[str] = []
        size = 0
        stream = stream_turn(self._provider, request, timing=self._timing, clock=self._clock,
                             first_chunk_timeout_s=self._first_s, idle_timeout_s=self._idle_s)  # fmt: skip
        async with contextlib.aclosing(stream) as chunks:
            async for chunk in chunks:
                if chunk.truncated or chunk.seq != len(parts):
                    raise MalformedAnswer("truncated or out-of-order output")
                size += len(chunk.text)
                if size > MAX_OUTPUT_CHARS:
                    raise MalformedAnswer("answer is too long")
                parts.append(chunk.text)
        return parse_answer("".join(parts))
