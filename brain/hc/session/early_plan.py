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
Security pass (2026-12-25): partials here are raw (the app's own filters, which drop Housefly's voice, room
audio, stop words, run later), so the early ACTION (never the read-only opening) starts only from the settle
timer, never from the relay's `warmed`, only on a partial `act_ok` accepts (settled, at least ACT_WORDS real
words, no hold or stop word), and never while Housefly is speaking or within QUIET_AFTER_S after (app channel
1.15 `speaking{on}`); Housefly starting to speak, an Esc or a new press cancel an early run between steps.

Release 2 item 2 (hc.cu.early_clause): while the user is still talking, a partial whose head is a closed
opening clause ("open YouTube and search for ...": hc.engine.opening) starts that clause alone once the clause
has stayed the same for `settle_s`, even though the rest of the partial keeps growing (the whole-partial
timer only fires at a pause). The same `may_act` guard applies, on the whole partial.

Pre-launch seam review HIGH 1 (plan.md § 9): a partial holding a spoken card number, one-time code or
password (hc.core.withheld) starts nothing early and drops what runs: no screenshot, no model call.
"""

import asyncio
import contextlib
from collections.abc import Callable
from typing import Any

from hc.core import withheld
from hc.cu.client import CuClient
from hc.cu.prewarm import Prewarm, key, task_text, words
from hc.engine import opening
from hc.session.session import RUN_AGENT

SETTLE_S = 0.5
MAX_EARLY = 3
MIN_WORDS = 2
CONTINUATIONS = frozenset({
    "and", "then", "to", "the", "a", "an", "so", "but", "or", "with", "for", "of", "in", "on", "at", "into",
    "from", "my", "your", "that", "if", "because", "also", "plus", "like",
})  # fmt: skip
ACT_WORDS = 3  # security pass HIGH: one word ("Netflix") from the room never opens anything
QUIET_AFTER_S = 1.5  # after Housefly's own voice ends (its tail can still be in the partial)
HOLDS = frozenset({"stop", "cancel", "wait", "pause", "nevermind", "don", "dont", "not", "no", "quit", "undo",
                   "listening"})  # fmt: skip
UNFINISHED_MARKS = (",", "-", "\u2013", "\u2014", "\u2026", ":", ";")  # en dash, em dash, ellipsis
Later = Callable[[float, Callable[[], None]], Any]  # (delay, callback) -> a handle with cancel()


def _call_later(delay: float, callback: Callable[[], None]) -> Any:
    return asyncio.get_running_loop().call_later(delay, callback)


def act_ok(text: str) -> bool:
    """Security pass HIGH: a partial an early ACTION may start on (the read-only opening needs only
    `settled_enough`): settled, at least ACT_WORDS real words, and no hold or stop word anywhere."""
    got = words(text)
    return settled_enough(text) and len(got) >= ACT_WORDS and not any(w in HOLDS for w in got)


def clause_ok(text: str) -> bool:
    """Release 2: the whole partial an early clause may act on: at least ACT_WORDS real words and no hold or
    stop word anywhere (it may end mid-thought: the clause at its head is closed)."""
    got = words(text)
    return len(got) >= ACT_WORDS and not any(w in HOLDS for w in got)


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
        self._clause: str | None = None  # Release 2: the closed opening clause at the partial's head (key)
        self._clause_timer: Any = None
        self.starts = 0  # early starts this utterance (at most MAX_EARLY)
        self.speaking = False  # app channel 1.15: Housefly's own voice is on
        self._quiet_ns = 0  # no early action before this (QUIET_AFTER_S after Housefly's voice ended)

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
            self._clause_off()
            self.prewarm.drop()

    def spoke(self, on: bool) -> None:
        """App channel 1.15: Housefly's voice started (any early run stops between steps) or ended."""
        self.speaking = on
        if on:
            self.prewarm.cancel_acts()
        else:
            self._quiet_ns = self._clock.monotonic_ns() + int(QUIET_AFTER_S * 1e9)

    def may_act(self, text: str, ok: Callable[[str], bool] = act_ok) -> bool:
        return (not self.speaking and self._clock.monotonic_ns() >= self._quiet_ns and not self._stopped()
                and ok(text))  # fmt: skip

    def heard(self, final: bool, text: str) -> None:
        if final or not isinstance(text, str):
            return
        self.partial = text
        self.prewarm.keep_only(text)  # other words than the running opening: the user kept talking
        self._cancel_timer()
        if withheld.has(text):  # plan.md § 9: a spoken card, code or password: no early model call at all
            self._clause_off()
            self.prewarm.drop()
            return
        if any(w in HOLDS for w in words(text)):  # "open YouTube and... no, wait": nothing more runs early
            self._clause_off()
            self.prewarm.drop()
            return
        self._track_clause(text)
        if settled_enough(text) and self.starts < MAX_EARLY:
            with contextlib.suppress(RuntimeError):  # no running loop: no timer (the pause still starts it)
                self._timer = self._later(self._settle_s, self._settled)

    def stable(self, text: str) -> None:
        """ADR 0088: the cloud's eager end of turn: this partial is stable, so the settle wait is skipped."""
        self.heard(False, text)
        if self._timer is not None and not self._stopped():
            self._cancel_timer()
            self._settled()

    def warmed(self, route: Any) -> bool:
        """The relay warmed `route` (the press, then the speech pause): start the early opening when there is
        a transcript and the route acts by vision (kept when the settled partial already started it)."""
        if route is not None:
            self._route = route
        return self._begin(route)  # security pass HIGH: the read-only opening only, never an early action

    def _settled(self) -> None:
        self._timer = None
        if not self._stopped():
            self._begin(self._route, acting=True)

    def _guarded(self, route: Any, text: str, ok: Callable[[str], bool] = act_ok) -> Any:
        """The actor, re-checked when the reply is in (Housefly may have started speaking meanwhile)."""
        actor, decisions = self._act, getattr(route, "decisions", None)
        if actor is None or not self.may_act(text, ok):
            return None

        async def act(state: Any, client: Any, batch: Any, cancel: Any) -> Any:
            if not self.may_act(text, ok) or (ok is clause_ok and not clause_ok(self.partial)):
                return None
            return await actor(state, client, batch, cancel, decisions)

        return act

    def _begin(self, route: Any, *, acting: bool = False) -> bool:
        if not self.partial.strip() or self._io is None or getattr(route, "acting", "ax") != "vision":
            return False
        if withheld.has(self.partial):  # plan.md § 9
            self.prewarm.drop()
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
        act = self._guarded(route, self.partial) if acting else None
        started = self.prewarm.begin(self.partial, provider, client, act=act)
        self.starts += int(started)
        return started

    def _track_clause(self, text: str) -> None:
        """A closed opening clause at the head: its own settle timer, kept while the clause stays the same."""
        got = opening.lead(task_text(text))
        wanted = key(got.clause) if got is not None and got.closed else None
        if wanted == self._clause:
            return
        self._clause_off()
        if wanted is None or self.starts >= MAX_EARLY:
            return
        self._clause = wanted
        with contextlib.suppress(RuntimeError):  # no running loop: no timer
            self._clause_timer = self._later(self._settle_s, self._clause_settled)

    def _clause_settled(self) -> None:
        self._clause_timer = None
        got = opening.lead(task_text(self.partial))
        if got is None or not got.closed or key(got.clause) != self._clause or self._stopped():
            return
        if withheld.has(self.partial):  # plan.md § 9: the whole partial, not only its head clause
            return
        route = self._route
        if self._io is None or getattr(route, "acting", "ax") != "vision" or self.starts >= MAX_EARLY:
            return
        act = self._guarded(route, self.partial, clause_ok)  # the whole partial: >= 3 words, no hold word
        if act is None:
            return
        send, inbox = self._io
        client = CuClient(send, inbox.cu, str(RUN_AGENT.id), self._clock, self._stopped)
        started = self.prewarm.begin_clause(got, getattr(route, "cu", None), client, act)
        self.starts += int(started)

    def _clause_off(self) -> None:
        self._clause = None
        timer, self._clause_timer = self._clause_timer, None
        if timer is not None:
            with contextlib.suppress(Exception):
                timer.cancel()

    def _cancel_timer(self) -> None:
        timer, self._timer = self._timer, None
        if timer is not None:
            with contextlib.suppress(Exception):
                timer.cancel()
