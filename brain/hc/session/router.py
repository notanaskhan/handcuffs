"""The server's one message handler for a run (F034): observations to the Inbox, `stop` to the StopSwitch.

A `stop` (agent agt_session only; any other agent is ignored) runs `StopSwitch.stop(source)`, which is
synchronous, then replies `stopped{cancelled}` through the server's send: that send is the handler's only
await, so the reply goes out with no clock wait (spec S-7). Every stop is answered, a repeat with
`cancelled: 0`, so the client always gets its acknowledgement. A failed reply is logged by type name only.
After the reply, one `stop` span per registered agent records the time from receipt to the sent reply.
Observations go to the Inbox, which drops them once the switch is stopped. Other types are ignored.
"""

import logging
import secrets
from collections.abc import Awaitable, Callable

from hc.core.clock import Clock
from hc.core.spans import SpanRecorder
from hc.session.observe_once import Inbox
from hc.session.stop import StopSwitch
from hc.wire.codec import Message, Observation, Stop, Stopped
from hc.wire.common import SESSION_AGENT
from hc.wire.session import StoppedBody

log = logging.getLogger("hc.session.router")
WIRE_MAJOR = 1  # ProtocolMajor accepts exactly 1
COUNT_MAX = 2**31 - 1
Send = Callable[[Message], Awaitable[None]]


def stopped_message(cancelled: int, ts_ns: int) -> Stopped:
    count = max(0, min(int(cancelled), COUNT_MAX))
    return Stopped(v=WIRE_MAJOR, id=f"msg_{secrets.token_hex(12)}", agent=SESSION_AGENT, ts_ns=ts_ns,
                   type="stopped", body=StoppedBody(cancelled=count))  # fmt: skip


class Router:
    def __init__(self, inbox: Inbox, switch: StopSwitch, *, clock: Clock) -> None:
        self.inbox, self.switch, self._clock = inbox, switch, clock
        self._send: Send | None = None
        self._timing: SpanRecorder | None = None

    def bind(self, send: Send, timing: SpanRecorder | None = None) -> None:
        """The server's send (it refuses once the session is gone) and the run's timing log."""
        self._send, self._timing = send, timing

    async def handle(self, message: Message) -> None:
        if isinstance(message, Observation):
            await self.inbox.handle(message)
        elif isinstance(message, Stop) and message.agent == SESSION_AGENT:
            start = self._clock.monotonic_ns()
            report = self.switch.stop(message.body.source)
            await self._reply(report.cancelled)
            self.switch.record_spans(self._timing, max(0, self._clock.monotonic_ns() - start) / 1e6)

    async def _reply(self, cancelled: int) -> None:
        if self._send is None:
            return
        try:
            await self._send(stopped_message(cancelled, self._clock.monotonic_ns()))
        except Exception as err:  # NotConnected or a closed transport: the local stop already happened
            log.warning("stopped reply not sent: %s", type(err).__name__)
