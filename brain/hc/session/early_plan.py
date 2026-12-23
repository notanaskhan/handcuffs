"""vision-p2 (ADR 0076): the app tree's half of planning on the early transcript (hc.cu.prewarm).

The relay's partial transcripts are remembered for the open utterance; at the speech pause (the relay warms
the route at `finishing`) and only when that route acts by vision, the tree's `Prewarm` starts the first
screenshot and model call on the latest partial. The task that arrives with the final text claims it, or it
is discarded. The transcript is the user's own speech: it is never logged here.
"""

from typing import Any

from hc.cu.client import CuClient
from hc.cu.prewarm import Prewarm
from hc.session.session import RUN_AGENT


class EarlyPlan:
    def __init__(self, clock: Any, stopped: Any) -> None:
        self.prewarm = Prewarm()
        self.partial = ""
        self._clock, self._stopped = clock, stopped
        self._io: tuple[Any, Any] | None = None  # (send, inbox) once the client is connected

    def bind(self, send: Any, inbox: Any) -> None:
        self._io = (send, inbox)

    def listen(self, op: str) -> None:
        """A new press starts with no transcript; an end or cancel keeps it until the pause."""
        if op == "start":
            self.partial = ""
            self.prewarm.drop()

    def heard(self, final: bool, text: str) -> None:
        if not final and isinstance(text, str):
            self.partial = text

    def warmed(self, route: Any) -> bool:
        """The relay warmed `route` (the press, then the speech pause): start the early opening when there is
        a transcript and the route acts by vision."""
        if not self.partial.strip() or self._io is None or getattr(route, "acting", "ax") != "vision":
            return False
        provider = getattr(route, "cu", None)
        if provider is None:
            return False
        send, inbox = self._io
        client = CuClient(send, inbox.cu, str(RUN_AGENT.id), self._clock, self._stopped)
        return self.prewarm.begin(self.partial, provider, client)
