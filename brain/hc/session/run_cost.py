"""The running cost estimate of `hc run` turns (F116, docs/sprints/F116.md rev 2 items 8-10).

`Tally` follows one turn's chunks: the provider-reported usage is assigned (the last one wins, never summed)
and the output characters are counted once per chunk seq. `record` runs once per turn through the F066 feed's
once-flag (ok, discarded, cancelled, stopped or abandoned): it prices the turn, adds it to the session's
meter for the agent and writes the `cost` span. Without provider usage the tokens are approximate: input =
the prompt's `est_tokens` (F098), output = ceil(output chars / 3). `print_line` prints the session's running
estimate.

Cost is disclosure, not safety: every step runs under `suppress(Exception)` so it can never change a turn's
outcome, exit code or other output. Only counts and names reach it, never the task, prompt or screen text.
"""

import contextlib
import math
from collections.abc import Callable
from dataclasses import dataclass, field

from hc.core.clock import Clock
from hc.core.ids import TurnId
from hc.core.refs import AppRef
from hc.core.spans import SpanRecorder
from hc.providers.base import Chunk
from hc.session.session import Session
from hc.telemetry import cost
from hc.telemetry.usage import Usage


@dataclass(slots=True)
class Tally:
    usage: Usage | None = None
    out_chars: int = 0
    seen: set[int] = field(default_factory=set)
    provider_error: bool = False  # the turn ended with a ProviderError
    not_sent: bool = False  # refused before any request was sent (F089 vision refusal): never priced

    @property
    def maybe_unbilled(self) -> bool:
        """A ProviderError before any chunk (connection refused, say): maybe never billed."""
        return self.provider_error and not self.seen

    def see(self, chunk: Chunk) -> None:
        if chunk.usage is not None:
            self.usage = chunk.usage
        if chunk.seq not in self.seen:
            self.seen.add(chunk.seq)
            self.out_chars += len(chunk.text)


@dataclass(frozen=True, slots=True, kw_only=True)
class Call:
    """What a turn's model call was: names and counts only."""

    provider: str
    model: str
    custom_host: bool
    app: AppRef
    turn: TurnId
    est_tokens: int


def record(session: Session, call: Call, tally: Tally, timing: SpanRecorder, clock: Clock) -> None:
    if tally.not_sent:
        return
    got: cost.Estimate | None = None
    with contextlib.suppress(Exception):
        approx = tally.usage is None
        usage = tally.usage or Usage(max(1, call.est_tokens), math.ceil(tally.out_chars / 3))
        if tally.maybe_unbilled:
            got = cost.unknown(call.provider, call.model, usage, "maybe_unbilled")
        else:
            got = cost.estimate(session.cost.prices, call.provider, call.model, usage, approx=approx,
                                today=clock.today(), custom_host=call.custom_host)  # fmt: skip
    if got is None:  # the estimate failed: the session total becomes unknown, and no span is made up
        with contextlib.suppress(Exception):
            session.cost.add(session.agent.id, cost.failed(call.provider, call.model), job="planner")
        return
    with contextlib.suppress(Exception):
        session.cost.add(session.agent.id, got, job="planner")
    with contextlib.suppress(Exception):
        timing.span(agent=session.agent.id, turn=call.turn, span="cost", ms=0, model=call.model,
                    provider=call.provider, app=call.app.bundle_id, cost=got.counts())  # fmt: skip


def print_line(session: Session, tag: str, clock: Clock, out: Callable[[str], None],
               err: Callable[[str], None]) -> None:  # fmt: skip
    with contextlib.suppress(Exception):
        line, note = session.cost.summary(clock.today())
        out(f"{tag} {line}")
        if note is not None:
            err(note)
