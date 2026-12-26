"""Run one planner turn against a provider: timing, timeouts, cancellation, scrubbed errors (plan.md 5.1).

Everything that could make a span write fail is validated before streaming, so the `finally` that records
the inference span never masks the real error or a cancellation. Errors leave with a scrubbed message and
no chained exception (spec S-11). Cancellation and interpreter exits pass through untouched.
Given `prompt_counts` (F098), the turn's `prompt` span (sizes only, never text) is written first.
A request with images needs `image_support`, a supported verdict for this `job`, provider, model and
route (the adapter's `url_hash`) (F089): without one it is `VisionRefused` before the provider is asked,
with an `inference` span `refused`. This is the one way to a provider's stream (guardrail
tests/guardrails/stream_choke.py).

chrome-task: the inference span names how the provider stopped when that is worth knowing: `cut_off` after
a truncated chunk (the output limit, which thinking counts toward), or the closed stop name an adapter put in
its fixed error text ("unexpected stop reason (tool_use)"); never any other error text.

Callers wrap the result in `contextlib.aclosing(stream_turn(...))` so an abandoned turn closes the
provider at once. Adapters must not swallow CancelledError; if one does, a late chunk still times out.
"""

import asyncio
import contextlib
import dataclasses
import re
from collections.abc import AsyncGenerator

from hc.core import withheld
from hc.core.clock import Clock
from hc.core.spans import SpanRecorder
from hc.providers import anthropic_events, gemini_events
from hc.providers.base import (
    Chunk,
    Provider,
    ProviderError,
    ProviderRequest,
    ProviderTimeout,
    check_provider,
    check_timeout,
    valid_chunk,
)
from hc.providers.scrub import scrub
from hc.providers.vision import ImageSupport, VisionRefused, check_request
from hc.telemetry.timing import PromptCounts

_PASS_THROUGH = (asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit)
CLOSE_TIMEOUT_S = 0.1
CUT_OFF = "cut_off"
STOP_NAMES = anthropic_events.NAMED_STOPS | gemini_events.FINISH_NAMED | gemini_events.BLOCK_NAMED
_NAMED = re.compile(r" \(([A-Za-z_]{1,40})\)")


async def stream_turn(
    provider: Provider,
    request: ProviderRequest,
    *,
    timing: SpanRecorder,
    clock: Clock,
    first_chunk_timeout_s: float,
    idle_timeout_s: float,
    prompt_counts: PromptCounts | None = None,
    image_support: ImageSupport | None = None,
    job: str | None = None,
) -> AsyncGenerator[Chunk]:
    check_provider(provider)
    if not isinstance(request, ProviderRequest):
        raise TypeError("stream_turn needs a ProviderRequest")
    check_timeout(first_chunk_timeout_s, "first_chunk_timeout_s")
    check_timeout(idle_timeout_s, "idle_timeout_s")
    if prompt_counts is not None and type(prompt_counts) is not PromptCounts:  # no subclasses
        raise TypeError("prompt_counts must be PromptCounts (counts only, F098)")

    def span(name: str, outcome: str | None = None, stop: str | None = None) -> None:
        ms = (clock.monotonic_ns() - start) / 1e6
        timing.span(
            agent=request.agent,
            turn=request.turn,
            span=name,
            ms=ms,
            model=request.model,
            provider=provider.name,
            app=request.app.bundle_id,
            outcome=outcome,
            stop=stop,
        )

    if prompt_counts is not None:  # counts only, validated by PromptCounts; written before the model is asked
        timing.span(agent=request.agent, turn=request.turn, span="prompt", ms=prompt_counts.ms,
                    model=request.model, provider=provider.name, app=request.app.bundle_id,
                    prompt_chars=prompt_counts.chars, est_tokens=prompt_counts.est_tokens,
                    trimmed_rows=prompt_counts.trimmed_rows)  # fmt: skip
    start = clock.monotonic_ns()
    try:
        route_url = getattr(provider, "url_hash", None)  # F089: the verdict must name this very route
        check_request(request, provider.name, route_url, job, image_support)
    except VisionRefused:
        with contextlib.suppress(Exception):
            span("inference", "refused")
        raise
    outcome = "error"
    error: BaseException | None = None
    first = True
    timed = False
    cut = False
    request = _withheld(request)  # plan.md § 9: no spoken card, code or password reaches any text model
    chunks = provider.stream(request)
    try:
        while True:
            limit = first_chunk_timeout_s if first else idle_timeout_s
            chunk = await _next(chunks, limit)
            if chunk is _END:
                outcome = "ok"
                break
            if chunk is _LATE:
                outcome = "timeout"
                error = ProviderTimeout("no first chunk in time" if first else "stream stalled")
                break
            if not valid_chunk(chunk):
                error = ProviderError("provider yielded something that is not a valid chunk")
                break
            first = False
            cut = cut or chunk.truncated
            if not timed and chunk.text:
                timed = True
                span("ttft")  # the first chunk with text; an empty truncated marker never counts
            yield chunk
    except BaseException as err:
        if isinstance(err, _PASS_THROUGH):
            outcome = "cancelled"
            raise
        bare = _bare_pass_through(err)
        outcome = (
            "cancelled" if bare is not None else "timeout" if isinstance(err, ProviderTimeout) else "error"
        )
        error = bare if bare is not None else _scrubbed(err)
    finally:
        await _close(chunks)
        with contextlib.suppress(Exception):
            span("inference", outcome, CUT_OFF if cut else _stop_name(error))
    if error is not None:
        raise error  # raised outside every handler: no __cause__ or __context__ holding the original


def _withheld(request: ProviderRequest) -> ProviderRequest:
    """The request with spoken card numbers, codes and passwords withheld from its texts (core.withheld)."""
    system, prompt = withheld.scrub(request.system), withheld.scrub(request.prompt)
    if system == request.system and prompt == request.prompt:
        return request
    return dataclasses.replace(request, system=system, prompt=prompt)


def _stop_name(error: BaseException | None) -> str | None:
    """The closed stop name at the end of an adapter's fixed error text, or None."""
    if not isinstance(error, ProviderError):
        return None
    with contextlib.suppress(Exception):
        found = _NAMED.search(str(error))
        if found is not None and found.end() == len(str(error)) and found.group(1) in STOP_NAMES:
            return found.group(1)
    return None


_END = object()
_LATE = object()


async def _pull(chunks: AsyncGenerator[Chunk]) -> object:
    try:
        return await anext(chunks)
    except StopAsyncIteration:
        return _END


async def _next(chunks: AsyncGenerator[Chunk], limit: float) -> object:
    """The next chunk, _END, or _LATE. The pull runs in its own task, so neither a stalled provider nor a
    provider's slow cleanup on cancel can hold this turn for more than CLOSE_TIMEOUT_S past its limit."""
    pull = asyncio.ensure_future(_pull(chunks))
    try:
        done, _ = await asyncio.wait({pull}, timeout=limit)
    except asyncio.CancelledError:
        await _abandon(pull)
        raise
    if not done:
        await _abandon(pull)
        return _LATE
    return pull.result()


async def _abandon(pull: asyncio.Future[object]) -> None:
    pull.cancel()
    with contextlib.suppress(BaseException):
        await asyncio.wait({pull}, timeout=CLOSE_TIMEOUT_S)
    pull.add_done_callback(_retrieve)  # if it finishes later, its outcome is consumed, never logged


def _retrieve(pull: asyncio.Future[object]) -> None:
    if not pull.cancelled():
        pull.exception()


def _bare_pass_through(err: BaseException) -> BaseException | None:
    """Cancellation or exit inside an exception group comes out bare, never with the group's other errors."""
    if not isinstance(err, BaseExceptionGroup):
        return None
    for kind in (KeyboardInterrupt, SystemExit, asyncio.CancelledError):
        if err.subgroup(kind) is not None:
            return kind()
    return None


def _safe_str(err: BaseException) -> str:
    try:
        return str(err)
    except Exception:
        return ""


def _scrubbed(err: BaseException) -> ProviderError:
    """Never calls the original class's constructor (adapters may define their own)."""
    if isinstance(err, ProviderTimeout):
        return ProviderTimeout(scrub(_safe_str(err)))
    if isinstance(err, ProviderError):
        return ProviderError(scrub(_safe_str(err)))
    return ProviderError(scrub(f"{type(err).__name__}: {_safe_str(err)}"))


async def _close(chunks: AsyncGenerator[Chunk]) -> None:
    """Close the provider stream; a slow close can't hold up cancellation for more than CLOSE_TIMEOUT_S."""
    with contextlib.suppress(Exception):
        async with asyncio.timeout(CLOSE_TIMEOUT_S):
            await chunks.aclose()
