"""The latency probe and the slow-model warning (F089, docs/sprints/F089.md sections 2 and 4; ADR 0013).

`probe_latency` sends one fixed, tiny request through `stream_turn` (its timeouts, cancellation and
scrubbed errors) and measures, on the injected clock, the time to the first chunk with text (TTFT) and to
the end of the stream. There is no parameter for text, an app or images: the request is built here from
constants only, so it can never carry screen content. stream_turn's own `ttft`/`inference` spans are
dropped; the probe writes `probe_ttft` and `probe` instead, so a check never counts as a real turn.

Time per step is at least the probe's total (its answer is a few tokens). It warns over the job's target:
planner STEP_WARN_S, the spec section 7 p95 for "end of speech -> first action" with a cloud planner
(spec.md:124); decisions DECISION_WARN_S, the decision check's own timeout (decide/check.py:28), past which
a decision model just times out and the agent asks.
"""

import contextlib
from contextlib import aclosing
from dataclasses import dataclass

from hc.core.clock import Clock
from hc.core.ids import AgentId, TurnId
from hc.core.printable import safe_text
from hc.core.refs import AppRef
from hc.core.spans import SpanRecorder
from hc.providers.base import Provider, ProviderError, ProviderRequest, ProviderTimeout
from hc.providers.run import stream_turn

__all__ = ["DECISION_WARN_S", "OUTCOMES", "PROBE_MAX_TOKENS", "PROBE_PROMPT", "PROBE_SYSTEM", "STEP_WARN_S",
           "ProbeResult", "probe_latency", "slow_warning"]  # fmt: skip

PROBE_SYSTEM = "Reply with the single word ok."
PROBE_PROMPT = "ok"
PROBE_MAX_TOKENS = 8
PROBE_APP = AppRef(bundle_id="dev.handcuffs.check", pid=None, name="handcuffs check")
FIRST_CHUNK_TIMEOUT_S = 15.0
IDLE_TIMEOUT_S = 10.0
STEP_WARN_S = 3.5
DECISION_WARN_S = 0.4
OUTCOMES = frozenset({"ok", "timeout", "error"})
_TARGETS = {"planner": (STEP_WARN_S, "each step"), "decisions": (DECISION_WARN_S, "each decision check")}


@dataclass(frozen=True, slots=True)
class ProbeResult:
    outcome: str  # ok | timeout | error; an error's text is never kept
    ttft_ms: float | None  # None: no text arrived
    total_ms: float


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


def slow_warning(job: str, provider: str, model: str, result: ProbeResult) -> str | None:
    """The warning line when the job's model is over its target, else None. Names only, never a URL or key."""
    target, each = _TARGETS[job]
    who = f"{job} ({safe_text(provider, 40)} {safe_text(model, 100)})"
    if result.outcome == "timeout" and result.ttft_ms is None:
        return (f"hc: slow model: {who} didn't answer the latency check within {FIRST_CHUNK_TIMEOUT_S:g} s; "
                f"{each} will take at least that long.")  # fmt: skip
    if result.outcome == "error" or result.total_ms / 1000 <= target:
        return None
    total = result.total_ms / 1000
    took = ("gave no text and took" if result.ttft_ms is None
            else f"took {result.ttft_ms / 1000:.1f} s to the first token and")  # fmt: skip
    return (f"hc: slow model: {who} {took} {total:.1f} s in total on its last check; {each} will take at "
            f"least {total:.1f} s, over the {target:.1f} s target.")  # fmt: skip
