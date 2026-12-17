"""ModelDecider: a Decider backed by a provider, on F016's stream_turn (F046 rev 2.1, F092).

The request comes only from the injected `request_factory`, which session code builds from
`prompts/decision.py` (the fixed template and fenced data); this module never writes prompt text.

Output is collected and parsed strictly against the question's own template (decide.answers.parse_for), so
each of the four questions accepts only its own answers. The stream is the `decisions` job (F089:
`stream_turn(..., job="decisions")`); a decision request never carries an image. Malformed, raised as
MalformedAnswer: more than MAX_OUTPUT_CHARS characters in all (reading stops at once), a truncated marker
(the model hit its output limit, F085/F086), or chunk seqs that aren't 0, 1, 2, ... (a duplicate or a gap).
Empty chunks add nothing. Provider failures leave as stream_turn's scrubbed ProviderError. The stream is
always closed (aclosing), also on check_decision's timeout and on cancellation.

F151: each request actually streamed is recorded in a DecisionCall (decide.calls: ids, names and counts)
handed once to `on_call` before the first chunk; its `done` is set in a `finally`, on every exit. The sink
and the record can never change an answer: both are under `suppress(Exception)`, and pricing happens later
in the session, never here.
"""

import contextlib
from collections.abc import Callable
from enum import StrEnum
from typing import Any

from hc.core.clock import Clock
from hc.core.ids import ActionId
from hc.core.spans import SpanRecorder
from hc.decide.answers import MAX_OUTPUT_CHARS, MalformedAnswer, answers_for, parse_for
from hc.decide.calls import CallSink, DecisionCall
from hc.providers.base import Chunk, Provider, ProviderError, ProviderRequest, check_provider, check_timeout
from hc.providers.run import stream_turn
from hc.providers.vision import VisionRefused

JOB = "decisions"
STREAM_TIMEOUT_S = 1.0  # stream_turn's own limits; check_decision's shorter timeout normally fires first


class ModelDecider:
    def __init__(
        self,
        provider: Provider,
        request_factory: Callable[[Any], ProviderRequest],
        *,
        clock: Clock,
        timing: SpanRecorder,
        first_chunk_timeout_s: float = STREAM_TIMEOUT_S,
        idle_timeout_s: float = STREAM_TIMEOUT_S,
        on_call: CallSink | None = None,
    ) -> None:
        check_provider(provider)
        if not callable(request_factory):
            raise TypeError("request_factory must be callable")
        check_timeout(first_chunk_timeout_s, "first_chunk_timeout_s")
        check_timeout(idle_timeout_s, "idle_timeout_s")
        self._provider, self._factory = provider, request_factory
        self._clock, self._timing = clock, timing
        self._first_s, self._idle_s = first_chunk_timeout_s, idle_timeout_s
        if on_call is not None and not callable(on_call):
            raise TypeError("on_call must be callable")
        self._on_call = on_call

    async def decide(self, question: Any) -> StrEnum:
        template = getattr(question, "template", None)
        answers_for(template)  # an unknown template is refused before any request is built
        request = self._factory(question)
        if type(request) is not ProviderRequest:
            raise TypeError("request_factory must return a ProviderRequest")
        parts: list[str] = []
        size = 0
        call: DecisionCall | None = None
        try:
            call = self._open(question, request)
            stream = stream_turn(self._provider, request, timing=self._timing, clock=self._clock,
                                 first_chunk_timeout_s=self._first_s, idle_timeout_s=self._idle_s,
                                 job=JOB)  # fmt: skip
            async with contextlib.aclosing(stream) as chunks:
                async for chunk in chunks:
                    _see(call, chunk)
                    if chunk.truncated or chunk.seq != len(parts):
                        raise MalformedAnswer("truncated or out-of-order output")
                    size += len(chunk.text)
                    if size > MAX_OUTPUT_CHARS:
                        raise MalformedAnswer("answer is too long")
                    parts.append(chunk.text)
        except ProviderError:
            if call is not None:
                call.provider_error = True
            raise
        except VisionRefused:
            if call is not None:
                call.not_sent = True
            raise
        finally:
            if call is not None:
                call.done = True
        return parse_for(template, "".join(parts))  # type: ignore[arg-type]  # checked above

    def _open(self, question: Any, request: ProviderRequest) -> DecisionCall | None:
        """The call's record, handed to the sink once. Never raises: a broken record or sink is no record."""
        if self._on_call is None:
            return None
        call = None
        with contextlib.suppress(Exception):
            action = getattr(question, "action_id", None)
            call = DecisionCall(agent=request.agent, turn=request.turn,
                                action=action if type(action) is ActionId else None,
                                app=request.app.bundle_id, model=request.model,
                                provider=str(getattr(self._provider, "name", "")),
                                prompt_chars=len(request.system) + len(request.prompt))  # fmt: skip
            self._on_call(call)
        return call


def _see(call: DecisionCall | None, chunk: Chunk) -> None:
    if call is not None:
        with contextlib.suppress(Exception):
            call.see(chunk)
