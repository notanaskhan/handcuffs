"""The session's one way to send to the client (F030 Rev 2 item 6, F040 security review).

`build_observe()` here is the only way a request reaches `send()`: it calls `act.observe.build_observe`
(which asks `may_observe` first) and remembers the exact object it got back. `send()` accepts only an
object it handed out, by identity, and only once. A hand-built observe, a copy, any act and anything else
raise `NotSendable` and nothing is written.
Private mode (F042): the sender is built with the session's `private_app` and puts it in every request;
callers can't leave it out or change it per call (`Session.sender()` builds the run's sender).
Acts are F049's (sent from dispatcher outputs, through here), so in this build no act can be sent at all.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from hc.act.observe import Refused, build_observe
from hc.core.refs import AgentRef, AppRef
from hc.safety.labels import Labels

Send = Callable[[Any], Awaitable[None]]


class NotSendable(TypeError):
    """Only observe requests this sender built may be sent (fixed message, nothing echoed)."""


class Sender:
    def __init__(self, send: Send, *, private_app: str | None = None) -> None:
        self._send = send
        self._private_app = private_app
        self._issued: list[object] = []

    @property
    def private_app(self) -> str | None:
        """Private mode's one app, fixed at construction (read-only)."""
        return self._private_app

    def build_observe(
        self, agent: AgentRef, app: AppRef, labels: Labels, *, budget_ms: int, ts_ns: int, step: bool = False
    ) -> object:
        """The request (remembered for one send), or `Refused` from the producer. `step` (F051): a step
        observe, which leaves the client's records of the turn's observation alone."""
        request = build_observe(agent, app, labels, budget_ms=budget_ms, ts_ns=ts_ns,
                                private_app=self._private_app, step=step)  # fmt: skip
        if not isinstance(request, Refused):
            self._issued.append(request)
        return request

    async def send(self, message: object) -> None:
        for i, issued in enumerate(self._issued):
            if issued is message:
                del self._issued[i]
                break
        else:
            raise NotSendable("only an observe request built by build_observe may be sent")
        await self._send(message)


__all__ = ["NotSendable", "Refused", "Send", "Sender"]
