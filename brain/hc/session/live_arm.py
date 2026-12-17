"""The one place a run arms Live (F036, ADR 0030; the only `ArmExchange.request` caller,
tests/guardrails/arm_path.py).

`arm_live` runs once the client said hello, after the user typed the phrase. In order:
1. the run's stop switch is set → refused (`stopped`), nothing sent;
2. the brain's own mirror of the stop tap (`TapWatch.refusal()`, F035) → its fixed text, nothing sent;
3. `ArmExchange.request` (fail closed, one 1 s deadline, ADR 0023);
4. the stop switch is re-checked right after `request` returns: a stop that landed meanwhile never arms and
   owes the client a `disarm{stop}` (F136 security review c);
5. `LiveState.begin`, then `TapWatch.check()` at once, so a tap that went bad during the wait ends Live now.
One `arm` span is recorded (outcome and reason enum only). A refusal's line is the brain's own fixed text
(hc.session.live_text): nothing from the client is ever printed.

`LiveRun` is the run's disarm duty: its stop hook (`StopSwitch.add_stop_hook`) ends a pending wait at once
(`ArmExchange.on_stop`) and, if Live, sends `disarm{stop}`; `finish` sends `disarm{quit}` or `{error}` at the
end of the run. Every disarm goes through `ArmExchange.disarm` (tracked, bounded; the Link drains it before
close).
"""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from hc.core.clock import Clock
from hc.core.ids import AgentId
from hc.core.spans import SpanRecorder
from hc.session import live_text
from hc.session.arming import ArmExchange, PeerHello
from hc.session.live import LiveState
from hc.session.stop import StopSwitch
from hc.session.tap_watch import TapWatch
from hc.wire.codec import Message
from hc.wire.session import DisarmReason

Send = Callable[[Message], Awaitable[None]]
SESSION = AgentId("agt_session")
log = logging.getLogger("hc.session.live_arm")


@dataclass(frozen=True, slots=True)
class LiveVerdict:
    armed: bool
    reason: str | None  # the refusal reason enum value (never client text); None when armed
    text: str | None  # the fixed line to print on a refusal; None when armed or stopped


def refusal_text(reason: str, stopped: bool) -> str | None:
    """The fixed line for a refusal. A stop wins (the run is ending: its own outcome says so). A client
    `stopped` while our switch is clear is unexpected: `LIVE_UNAVAILABLE`. Unknown reasons: the same."""
    if stopped:
        return None
    return live_text.REFUSAL_TEXT.get(reason, live_text.LIVE_UNAVAILABLE)


@dataclass
class LiveRun:
    exchange: ArmExchange
    live: LiveState
    switch: StopSwitch
    send: Send

    def install(self) -> None:
        """Before anything can arm: the stop hook (it runs at once if the switch is already stopped)."""
        self.switch.add_stop_hook(self._on_stop)

    def _on_stop(self) -> None:
        self.exchange.on_stop()
        if self.live.end():
            self.exchange.disarm(self.send, "stop")

    def finish(self, reason: DisarmReason) -> None:
        """The run is over (`quit`) or failed (`error`): disarm if still Live. Idempotent."""
        if self.live.end():
            self.exchange.disarm(self.send, reason)


async def arm_live(
    run: LiveRun, peer: PeerHello, tap: TapWatch, *, clock: Clock, timing: SpanRecorder | None, app: str
) -> LiveVerdict:
    start = clock.monotonic_ns()
    verdict = await _arm(run, peer, tap)
    _span(timing, app, verdict, run.switch.stopped, max(0, clock.monotonic_ns() - start) / 1e6)
    if verdict.armed:
        tap.check()  # a tap that went bad during the wait stops the run now (permission_lost)
    return verdict


async def _arm(run: LiveRun, peer: PeerHello, tap: TapWatch) -> LiveVerdict:
    switch = run.switch
    if switch.stopped:
        return LiveVerdict(False, "stopped", None)
    tap_refusal = tap.refusal()
    if tap_refusal is not None:
        return LiveVerdict(False, "stop_tap_unhealthy", tap_refusal)
    outcome = await run.exchange.request(run.send, peer)
    if switch.stopped:  # a stop landed while we waited (or as the answer came back): never arm
        if outcome.armed:
            run.exchange.disarm(run.send, "stop")
        return LiveVerdict(False, "stopped", None)
    if not outcome.armed:
        reason = str(outcome.reason)
        return LiveVerdict(False, reason, refusal_text(reason, switch.stopped))
    if not run.live.begin(outcome, stopped=switch.is_stopped):
        run.exchange.disarm(run.send, "error")
        return LiveVerdict(False, "unavailable", live_text.LIVE_UNAVAILABLE)
    return LiveVerdict(True, None, None)


def _span(timing: SpanRecorder | None, app: str, verdict: LiveVerdict, stopped: bool, ms: float) -> None:
    if timing is None:
        return
    outcome = "armed" if verdict.armed else "stopped" if stopped else "refused"
    if not verdict.armed and verdict.reason == "timeout":
        outcome = "timeout"
    try:
        timing.span(agent=SESSION, span="arm", ms=ms, app=app, outcome=outcome)
    except Exception as err:  # a broken timing log never changes arming
        log.warning("arm span not recorded: %s", type(err).__name__)
