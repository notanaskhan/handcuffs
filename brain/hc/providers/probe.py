"""The latency probe (F089, docs/sprints/F089.md section 2; ADR 0013). Only `hc check` uses it (guardrail
tests/guardrails/no_probe.py); results and the slow-model warning live in `hc.providers.latency`.

`probe_latency` sends one fixed, tiny request through `stream_turn` (its timeouts, cancellation and
scrubbed errors) and measures, on the injected clock, the time to the first chunk with text (TTFT) and to
the end of the stream. There is no parameter for text, an app or images: the request is built here from
constants only, so it can never carry screen content. stream_turn's own `ttft`/`inference` spans are
dropped; the probe writes `probe_ttft` and `probe` instead, so a check never counts as a real turn.
"""

import contextlib
from contextlib import aclosing

from hc.core.clock import Clock
from hc.core.ids import AgentId, TurnId
from hc.core.refs import AppRef
from hc.core.spans import SpanRecorder
from hc.providers.base import Provider, ProviderError, ProviderRequest, ProviderTimeout
from hc.providers.latency import (
    DECISION_WARN_S,
    FIRST_CHUNK_TIMEOUT_S,
    OUTCOMES,
    STEP_WARN_S,
    ProbeResult,
    slow_warning,
)
from hc.providers.run import stream_turn

__all__ = ["DECISION_WARN_S", "FIRST_CHUNK_TIMEOUT_S", "OUTCOMES", "PROBE_MAX_TOKENS", "PROBE_PROMPT",
           "PROBE_SYSTEM", "STEP_WARN_S", "ProbeResult", "probe_latency", "slow_warning"]  # fmt: skip

PROBE_SYSTEM = "Reply with the single word ok."
PROBE_PROMPT = "ok"
PROBE_MAX_TOKENS = 8
PROBE_APP = AppRef(bundle_id="dev.handcuffs.check", pid=None, name="handcuffs check")
IDLE_TIMEOUT_S = 10.0


class _Dropped:
    def span(self, **_: object) -> None:
        return None


async def probe_latency(provider: Provider, model: str, *, agent: AgentId, clock: Clock,
                        timing: SpanRecorder | None) -> ProbeResult:  # fmt: skip
    request = ProviderRequest(agent=agent, turn=TurnId.new(), app=PROBE_APP, model=model, system=PROBE_SYSTEM,
                              prompt=PROBE_PROMPT, max_output_tokens=PROBE_MAX_TOKENS)  # fmt: skip
    start = clock.monotonic_ns()
    ttft: float | None = None
    outcome = "ok"
    try:
        chunks = stream_turn(provider, request, timing=_Dropped(), clock=clock,
                             first_chunk_timeout_s=FIRST_CHUNK_TIMEOUT_S,
                             idle_timeout_s=IDLE_TIMEOUT_S)  # fmt: skip
        async with aclosing(chunks):
            async for chunk in chunks:
                if ttft is None and chunk.text:
                    ttft = _ms(clock, start)
    except ProviderTimeout:
        outcome = "timeout"
    except ProviderError:
        outcome = "error"
    result = ProbeResult(outcome, ttft, _ms(clock, start))
    _spans(timing, agent, provider.name, model, result)
    return result


def _ms(clock: Clock, start: int) -> float:
    return max(0, clock.monotonic_ns() - start) / 1e6


def _spans(
    timing: SpanRecorder | None, agent: AgentId, provider: str, model: str, result: ProbeResult
) -> None:
    if timing is None:
        return
    with contextlib.suppress(Exception):  # a timing problem never fails the check
        if result.ttft_ms is not None:
            timing.span(agent=agent, span="probe_ttft", ms=result.ttft_ms, model=model, provider=provider)
        timing.span(agent=agent, span="probe", ms=result.total_ms, model=model, provider=provider,
                    outcome=result.outcome)  # fmt: skip
