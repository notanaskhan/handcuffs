"""The server's one message handler for a run (F034): observations to the Inbox, `stop` to the StopSwitch.

A `stop` (agent agt_session only; any other agent is ignored) runs `StopSwitch.stop(source)`, which is
synchronous, then replies `stopped{cancelled}` through the server's send: that send is the handler's only
await, so the reply goes out with no clock wait (spec S-7). A client may only claim the sources it can see
(gesture, button, permission_lost); anything else (peer_lost, signal: brain-side sources with their own exit
codes) is taken as `button` (security review). A repeat stop is answered with `cancelled: 0`, up to
MAX_REPEAT_REPLIES times, then no more (a client can't make the brain write without bound). A failed reply
is logged by type name only. After the first stop's reply, one `stop` span per registered agent records the
time from receipt to the sent reply; repeats write none.
Observations go to the Inbox, which drops them once the switch is stopped. F035: a client heartbeat
(agt_session) goes to the run's TapWatch, which may stop the switch while Live (synchronously). F136:
an `arm_result` (agt_session) goes to the run's ArmExchange (`deliver`, synchronous, no reply); without
one it is ignored. F049: an `act_result` (any agent but agt_session) goes to the run's ActResults, which
matches agent and action id. F102: `listen_status` and `transcript` (agt_session) go to the app tree's voice
handler (`voice`, synchronous, no reply); without one they are ignored. Other types are ignored.
"""

import logging
import secrets
from collections.abc import Awaitable, Callable
from typing import Any

from hc.act.bring_forward import BringResults
from hc.core.clock import Clock
from hc.core.spans import SpanRecorder
from hc.session.act_send import ActResults
from hc.session.arming import ArmExchange
from hc.session.observe_once import Inbox
from hc.session.stop import StopSwitch
from hc.session.tap_watch import TapWatch
from hc.wire.codec import (
    ActResult,
    ArmResult,
    BringBackDone,
    BringForwardDone,
    Heartbeat,
    ListenStatus,
    Message,
    Observation,
    Stop,
    Stopped,
    TaskCancelled,
    Transcript,
)
from hc.wire.common import SESSION_AGENT
from hc.wire.session import StoppedBody

log = logging.getLogger("hc.session.router")
WIRE_MAJOR = 1  # ProtocolMajor accepts exactly 1
COUNT_MAX = 2**31 - 1
MAX_REPEAT_REPLIES = 8
CLIENT_SOURCES = frozenset({"gesture", "button", "permission_lost"})
Send = Callable[[Message], Awaitable[None]]


def stopped_message(cancelled: int, ts_ns: int) -> Stopped:
    count = max(0, min(int(cancelled), COUNT_MAX))
    return Stopped(v=WIRE_MAJOR, id=f"msg_{secrets.token_hex(12)}", agent=SESSION_AGENT, ts_ns=ts_ns,
                   type="stopped", body=StoppedBody(cancelled=count))  # fmt: skip


class Router:
    def __init__(
        self,
        inbox: Inbox,
        switch: StopSwitch,
        *,
        clock: Clock,
        tap: TapWatch | None = None,
        arming: ArmExchange | None = None,
        acts: ActResults | None = None,
        brings: BringResults | None = None,
        voice: Callable[[Any], None] | None = None,
        cancels: Any = None,
    ) -> None:
        self.inbox, self.switch, self._clock, self.tap = inbox, switch, clock, tap
        self.arming, self.acts, self.brings = arming, acts, brings
        self.voice = voice  # F102: an app tree's push-to-talk relay (hc.session.voice_support.client_voice)
        self.cancels = (
            cancels  # F185: an app tree's CancelAcks (hc.session.task_handoff); agent-scoped acks only
        )
        self._send: Send | None = None
        self._timing: SpanRecorder | None = None
        self._repeats = 0

    def bind(self, send: Send, timing: SpanRecorder | None = None) -> None:
        """The server's send (it refuses once the session is gone) and the run's timing log."""
        self._send, self._timing = send, timing

    async def handle(self, message: Message) -> None:
        if isinstance(message, Observation):
            await self.inbox.handle(message)
        elif isinstance(message, Heartbeat):
            if self.tap is not None and message.agent == SESSION_AGENT:
                self.tap.beat(message.body.tap)
        elif isinstance(message, ArmResult):
            if self.arming is not None and message.agent == SESSION_AGENT:
                self.arming.deliver(message)
        elif isinstance(message, ActResult):
            if self.acts is not None and message.agent != SESSION_AGENT:
                self.acts.deliver(message)
        elif isinstance(message, BringForwardDone | BringBackDone):  # F053: only a pending wait's answer
            if self.brings is not None and message.agent != SESSION_AGENT:
                self.brings.deliver(message)
        elif isinstance(message, TaskCancelled):  # F185: only an expected (agent, task_seq) is taken
            if self.cancels is not None and message.agent != SESSION_AGENT:
                self.cancels.deliver(message)
        elif isinstance(message, ListenStatus | Transcript) and message.agent == SESSION_AGENT:
            if self.voice is not None:
                self.voice(message)
        elif isinstance(message, Stop) and message.agent == SESSION_AGENT:
            start = self._clock.monotonic_ns()
            source = message.body.source if message.body.source in CLIENT_SOURCES else "button"
            report = self.switch.stop(source)
            if not report.first:
                self._repeats += 1
                if self._repeats > MAX_REPEAT_REPLIES:
                    return
            await self._reply(report.cancelled)
            if report.first:
                self.switch.record_spans(self._timing, max(0, self._clock.monotonic_ns() - start) / 1e6)

    async def _reply(self, cancelled: int) -> None:
        if self._send is None:
            return
        try:
            await self._send(stopped_message(cancelled, self._clock.monotonic_ns()))
        except Exception as err:  # NotConnected or a closed transport: the local stop already happened
            log.warning("stopped reply not sent: %s", type(err).__name__)
