"""Run one planner turn against a provider: timing, timeouts, cancellation, scrubbed errors (plan.md 5.1).

Everything that could make a span write fail is validated before streaming, so the `finally` that records
the inference span never masks the real error or a cancellation. Errors leave with a scrubbed message and
no chained exception (spec S-11). Cancellation and interpreter exits pass through untouched.
"""

import asyncio
import contextlib
from collections.abc import AsyncGenerator

from hc.core.clock import Clock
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
from hc.telemetry.timing import TimingLog

_PASS_THROUGH = (asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit)


async def stream_turn(
    provider: Provider,
    request: ProviderRequest,
    *,
    timing: TimingLog,
    clock: Clock,
    first_chunk_timeout_s: float,
    idle_timeout_s: float,
) -> AsyncGenerator[Chunk]:
    check_provider(provider)
    if not isinstance(request, ProviderRequest):
        raise TypeError("stream_turn needs a ProviderRequest")
    check_timeout(first_chunk_timeout_s, "first_chunk_timeout_s")
    check_timeout(idle_timeout_s, "idle_timeout_s")

    def span(name: str, outcome: str | None = None) -> None:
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
        )

    start = clock.monotonic_ns()
    outcome = "error"
    first = True
    try:
        async with contextlib.aclosing(provider.stream(request)) as chunks:
            while True:
                limit = first_chunk_timeout_s if first else idle_timeout_s
                try:
                    async with asyncio.timeout(limit):
                        chunk = await anext(chunks)
                except StopAsyncIteration:
                    break
                except TimeoutError:
                    outcome = "timeout"
                    raise ProviderTimeout("no first chunk in time" if first else "stream stalled") from None
                if not valid_chunk(chunk):
                    raise ProviderError("provider yielded something that is not a valid chunk")
                if first:
                    first = False
                    span("ttft")
                yield chunk
        outcome = "ok"
    except _PASS_THROUGH:
        outcome = "cancelled"
        raise
    except ProviderError as err:
        raise type(err)(scrub(str(err))) from None
    except BaseException as err:  # any other failure: the message may hold a key, so it is scrubbed
        raise ProviderError(scrub(f"{type(err).__name__}: {err}")) from None
    finally:
        with contextlib.suppress(Exception):
            span("inference", outcome)
