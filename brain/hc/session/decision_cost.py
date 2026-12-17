"""Decisions-model calls in the running cost estimate (F151, docs/sprints/F151.md rev 2).

`DecisionCalls.open` is ModelDecider's `on_call` sink: an exact-type check and an append, nothing more, so
the gate's 400 ms check pays nothing for it. `flush` books what is pending, after the gate has returned:
the session calls it at every turn's end, before every printed cost line and (final) at its close.

Booking one call: never sent → nothing; still running → stays pending (only the final flush books it, as
`decision_unfinished`, and it's never booked again); a ProviderError before any chunk → `maybe_unbilled`;
otherwise the provider's usage, or approximate tokens (input ceil(prompt chars / 3), output
ceil(output chars / 3)), priced from the table under the decisions job, plus one `decision_cost` span.
Past MAX_PENDING the call isn't kept and one `too_many_pending` unknown is booked, so the total is never
silently short. Cost is disclosure, not safety: every step runs under `suppress(Exception)`.
"""

import contextlib
import math

from hc.core.clock import Clock
from hc.core.spans import SpanRecorder
from hc.decide.calls import DecisionCall
from hc.telemetry import cost
from hc.telemetry.cost import CostMeter
from hc.telemetry.usage import Usage

MAX_PENDING = 256
JOB = "decisions"
SPAN = "decision_cost"


class NoSpans:
    def span(self, **_: object) -> None:
        return None


class DecisionCalls:
    """The session's pending decisions-model calls (one per session)."""

    def __init__(self, *, custom_host: bool = False) -> None:
        self.custom_host = custom_host is True
        self.pending: list[DecisionCall] = []
        self.dropped: DecisionCall | None = None  # the first call past MAX_PENDING since the last flush

    def open(self, call: DecisionCall) -> None:
        if type(call) is not DecisionCall:
            return
        if len(self.pending) >= MAX_PENDING:
            self.dropped = self.dropped or call
            return
        self.pending.append(call)


def flush(calls: DecisionCalls, meter: CostMeter, *, timing: SpanRecorder, clock: Clock,
          final: bool = False) -> None:  # fmt: skip
    """Book every finished pending call (every pending call when `final`); idempotent once drained."""
    ready = [c for c in calls.pending if c.done or final]
    calls.pending = [c for c in calls.pending if not (c.done or final)]
    dropped, calls.dropped = calls.dropped, None
    for call in ready:
        _book(call, calls.custom_host, meter, timing, clock)
    if dropped is not None:
        with contextlib.suppress(Exception):
            usage = Usage(1, 0)
            meter.add(dropped.agent, cost.unknown(dropped.provider, dropped.model, usage, "too_many_pending"),
                      job=JOB)  # fmt: skip


def _book(call: DecisionCall, custom_host: bool, meter: CostMeter, timing: SpanRecorder,
          clock: Clock) -> None:  # fmt: skip
    if call.not_sent:
        return
    got: cost.Estimate | None = None
    with contextlib.suppress(Exception):
        reported = call.usage if type(call.usage) is Usage else None
        usage = reported or Usage(max(1, math.ceil(call.prompt_chars / 3)), math.ceil(call.out_chars / 3))
        if not call.done:
            got = cost.unknown(call.provider, call.model, usage, "decision_unfinished")
        elif call.provider_error and call.chunks == 0:
            got = cost.unknown(call.provider, call.model, usage, "maybe_unbilled")
        else:
            got = cost.estimate(meter.prices, call.provider, call.model, usage, approx=reported is None,
                                today=clock.today(), custom_host=custom_host)  # fmt: skip
    if got is None:  # the estimate failed: the total becomes unknown, and no span is made up
        with contextlib.suppress(Exception):
            meter.add(call.agent, cost.failed(call.provider, call.model), job=JOB)
        return
    with contextlib.suppress(Exception):
        meter.add(call.agent, got, job=JOB)
    with contextlib.suppress(Exception):
        timing.span(agent=call.agent, turn=call.turn, action=call.action, span=SPAN, ms=0, model=call.model,
                    provider=call.provider or None, app=call.app, cost=got.counts())  # fmt: skip
