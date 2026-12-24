"""vision-p2 (ADR 0076): the app tree's half of planning on the early transcript (hc.cu.prewarm).

The relay's partial transcripts are remembered for the open utterance; at the speech pause (the relay warms
the route at `finishing`) and only when that route acts by vision, the tree's `Prewarm` starts the first
screenshot and model call on the latest partial. The task that arrives with the final text claims it, or it
is discarded. The transcript is the user's own speech: it is never logged here.

vision-speed (ADR 0077): live the final arrived ~50 ms after `finishing`, so that start bought almost nothing.
The words, though, stop changing ~1.2-1.5 s before it (the client's hands-free endpoint and the app's settle
timer both wait that long). So the early opening also starts once a partial has stayed the same for
`settle_s` (it has at least two real words and doesn't end on a continuation word). A newer partial with other
words drops it; a later start for the same words (the pause) keeps it. At most MAX_EARLY starts per utterance
(each is one screenshot and one model call). An Esc (`listen{cancel}`) drops it.

act-on-partial-speech (ADR 0086): `bind(..., act=)` hands the tree's early actor (hc.session.early_session) to
each opening, so a reply made only of opening steps (open an app, a tab or a page, a Space, full screen) runs
while the user is still speaking, every step through the gate; nothing else ever runs early.
"""

import asyncio
import contextlib
from collections.abc import Callable
from typing import Any

from hc.cu.client import CuClient
from hc.cu.prewarm import Prewarm, key, words
from hc.session.session import RUN_AGENT

SETTLE_S = 0.5
MAX_EARLY = 3
MIN_WORDS = 2
CONTINUATIONS = frozenset({
    "and", "then", "to", "the", "a", "an", "so", "but", "or", "with", "for", "of", "in", "on", "at", "into",
    "from", "my", "your", "that", "if", "because", "also", "plus", "like",
})  # fmt: skip
UNFINISHED_MARKS = (",", "-", "\u2013", "\u2014", "\u2026", ":", ";")  # en dash, em dash, ellipsis
Later = Callable[[float, Callable[[], None]], Any]  # (delay, callback) -> a handle with cancel()


def _call_later(delay: float, callback: Callable[[], None]) -> Any:
    return asyncio.get_running_loop().call_later(delay, callback)


def settled_enough(text: str) -> bool:
    """At least two real words, not ending mid-thought (a continuation word, a trailing comma or dash)."""
    got = words(text)
    if len(got) < MIN_WORDS or got[-1] in CONTINUATIONS:
        return False
    return not text.rstrip().endswith(UNFINISHED_MARKS)


class EarlyPlan:
    def __init__(self, clock: Any, stopped: Any, *, settle_s: float = SETTLE_S,
                 later: Later | None = None) -> None:  # fmt: skip
        self.prewarm = Prewarm()
        self.partial = ""
        self._clock, self._stopped = clock, stopped
        self._io: tuple[Any, Any] | None = None  # (send, inbox) once the client is connected
        self._act: Any = None  # ADR 0086: the tree's early actor (None: nothing runs early)
        self._route: Any = None  # the route the relay last warmed (the press, then the pause)
        self._settle_s, self._later = settle_s, later or _call_later
        self._timer: Any = None
        self.starts = 0  # early starts this utterance (at most MAX_EARLY)

    def bind(self, send: Any, inbox: Any, act: Any = None) -> None:
        self._io, self._act = (send, inbox), act

    def listen(self, op: str) -> None:
        """A new press starts with no transcript; a cancel (Esc) drops the early work; an end keeps it until
        the pause."""
        if op == "start":
            self.partial = ""
            self.starts = 0
        if op in ("start", "cancel"):
            self._cancel_timer()
            self.prewarm.drop()

    def heard(self, final: bool, text: str) -> None:
        if final or not isinstance(text, str):
            return
        self.partial = text
        self.prewarm.keep_only(text)  # other words than the running opening: the user kept talking
        self._cancel_timer()
        if settled_enough(text) and self.starts < MAX_EARLY:
            with contextlib.suppress(RuntimeError):  # no running loop: no timer (the pause still starts it)
                self._timer = self._later(self._settle_s, self._settled)

    def warmed(self, route: Any) -> bool:
        """The relay warmed `route` (the press, then the speech pause): start the early opening when there is
        a transcript and the route acts by vision (kept when the settled partial already started it)."""
        if route is not None:
            self._route = route
        return self._begin(route)

    def _settled(self) -> None:
        self._timer = None
        if not self._stopped():
            self._begin(self._route)

    def _begin(self, route: Any) -> bool:
        if not self.partial.strip() or self._io is None or getattr(route, "acting", "ax") != "vision":
            return False
        provider = getattr(route, "cu", None)
        if provider is None:
            return False
        if self.prewarm.running(key(self.partial)):
            return True  # already started on these words: keep its head start
        if self.starts >= MAX_EARLY:
            return False
        send, inbox = self._io
        client = CuClient(send, inbox.cu, str(RUN_AGENT.id), self._clock, self._stopped)
        started = self.prewarm.begin(self.partial, provider, client, act=self._act)
        self.starts += int(started)
        return started

    def _cancel_timer(self) -> None:
        timer, self._timer = self._timer, None
        if timer is not None:
            with contextlib.suppress(Exception):
                timer.cancel()
