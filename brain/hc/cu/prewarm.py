"""vision-p2 (ADR 0076, design note § 8): plan on the early transcript.

At the speech pause (the client's `finishing`), the voice relay has the user's running transcript. On the
vision path the tree starts the task's first screenshot and first model call right then, on that text, so the
model is usually already answering when the final transcript arrives as the task. When the task starts:
- its text matches the early one (case, spacing and trailing punctuation aside): the first turn uses the
  ready screenshot, history and reply (time to first action drops by the overlap);
- it differs, or the early call failed: the early work is discarded (cancelled) and the turn starts fresh.

Nothing is posted early: only a read-only `screen` and the model call. Every action the reply holds still goes
hit-test -> gate -> ticket -> client when the task runs (hc.cu.calls), exactly as without a prewarm. The early
opening is fenced with its own tag; the task refuses typed text carrying that tag too (State.fence_tags).

vision-speed (ADR 0077): live, the final came ~50 ms after the speech pause, so a start at `finishing` gave
almost no head start, and most finals missed the key (the app drops a leading "Housefly," and the recognizer's
inner punctuation moves). Now the tree also starts when the partial has settled (hc.session.early_plan), the
key ignores all punctuation, fillers and a leading "[hey|ok] <name>", a second `begin` for the same key keeps
the opening already running, and an opening older than MAX_AGE_S is not used (the screen may have moved).

act-on-partial-speech (ADR 0086): with the tree's `act` (Live, no task running; hc.session.early_session), a
reply whose batch is only opening steps (hc.cu.early_gate: launch, open_url, Spaces, full screen) is executed
right away, each step through the gate (hc.cu.early_act), and the claiming task takes those results instead of
running the batch. An opening that is acting is never cancelled mid-step: a drop or a mismatch lets it finish
(SETTLE_S at most) and a mismatched task then starts from a fresh screenshot; what was opened stays open.

Release 2 item 2 (hc.cu.early_clause): `begin_clause` runs only the opening clause at the head of a longer
request ("open YouTube and ..."), keyed on the clause so the growing partial keeps it (`keep_only`, and a
full-partial `begin` whose head is that clause). Its claim never hands over a first turn: the task starts
fresh, and `take_note()` gives it what already ran.

Pre-launch seam review HIGH 1 (plan.md § 9): a partial or final holding a spoken card number, one-time code or
password (hc.core.withheld) starts no early opening and drops a running one; the task starts fresh and every
model call it makes carries the withheld text only.
"""

import asyncio
import contextlib
import re
import time
from dataclasses import dataclass
from typing import Any

from hc.core import withheld
from hc.cu import early_act, early_clause, early_gate
from hc.cu.calls import State, capture, image_of
from hc.cu.prompt import SYSTEM, opening, withhold
from hc.engine import opening as clauses
from hc.observe.fence import new_tag
from hc.providers.computer_use import CuContent, CuTurn

CLAIM_TIMEOUT_S = 30.0
MAX_AGE_S = 15.0
SETTLE_S = 10.0  # ADR 0086: how long a claim waits for an early opening that is still acting
NAME = "housefly"  # the agent's name, as the app's hands-free classifier drops it (HandsFreeCommand)
FORMER_NAMES = ("atlas",)  # transition (renamed 2026-12-25): the old name is still dropped, silently
_WORD = re.compile(r"[^\W_]+")
FILLERS = frozenset({"um", "uh", "uhm", "umm", "erm", "er", "ah", "oh", "hmm", "hm", "mm", "mhm", "mmm",
                     "huh"})  # fmt: skip
_GREETINGS = frozenset({"hey", "ok", "okay"})


def words(text: str, name: str = NAME) -> list[str]:
    """Casefolded words without punctuation or fillers, and without a leading "[hey|ok|okay] <name>"."""
    if not isinstance(text, str):
        return []
    got = [w for w in _WORD.findall(text.casefold()) if w not in FILLERS]
    targets = {name.casefold(), *FORMER_NAMES}
    if len(got) > 1 and got[0] in _GREETINGS and got[1] in targets:
        return got[2:]
    return got[1:] if got and got[0] in targets else got


def task_text(text: str, name: str = NAME) -> str:
    """The early text as the task will read: a leading "[hey|ok|okay] <name>," dropped (like the app)."""
    names = "|".join(re.escape(n) for n in (name, *FORMER_NAMES))
    lead = re.compile(rf"^\s*(?:(?:hey|ok|okay)[\s,]+)?(?:{names})\b[\s,.:]*", re.IGNORECASE)
    rest = lead.sub("", text, count=1)
    return rest if rest.strip() else text


def key(text: str, name: str = NAME) -> str:
    """The comparison key: the words joined with no separator, so "lo-fi", "lo fi" and "lofi" match."""
    return "".join(words(text, name))


@dataclass
class Opening:
    """A first turn done early: the history (with the opening and the reply), the state with its shot, the
    reply, the fence tag the opening used, and how long the early work had been running when claimed."""

    history: Any
    state: State
    reply: CuTurn
    tag: str
    head_start_ms: int
    ran: early_act.EarlyRan | None = None  # ADR 0086: the batch already ran early (opening steps only)
    stable_at: float = 0.0  # Release 2: monotonic seconds when this opening started (the stable partial)


class Prewarm:
    """One per app tree; at most one early opening at a time."""

    def __init__(self) -> None:
        self._slot: tuple[str, asyncio.Task[Any], float] | None = None
        self._clause: str | None = None  # Release 2: the slot runs this clause key only (early_clause)
        self._note: early_clause.Early | None = None  # what a claimed clause ran, for the task
        self._phase = early_act.Cancel()
        self._settling: list[asyncio.Task[Any]] = []  # dropped openings still acting
        self.hits = 0
        self.misses = 0

    def begin(self, text: str, provider: Any, client: Any, act: Any = None) -> bool:
        """Start the early opening for `text`, replacing any earlier one for other words; an opening already
        running (or done well) for the same words is kept. False when there's nothing to do."""
        wanted = key(text)
        if withheld.has(text):  # plan.md § 9: a spoken card, code or password: no early model call at all
            self.drop()
            return False
        if not wanted or provider is None or client is None:
            return False
        if self.running(wanted) or self._heads(text):
            return True  # the same words, or a clause opening at this partial's head: kept
        self.drop()
        self._phase = early_act.Cancel()
        task = asyncio.ensure_future(_open(task_text(text), provider, client, act, self._phase))
        self._slot = (wanted, task, time.monotonic())
        return True

    def begin_clause(self, got: clauses.Lead, provider: Any, client: Any, act: Any) -> bool:
        """Release 2: run the opening clause at the head of a longer request (hc.cu.early_clause)."""
        wanted = key(got.clause)
        if withheld.has(got.clause):  # plan.md § 9
            self.drop()
            return False
        if not wanted or client is None or act is None:
            return False
        if self.running(wanted):
            return True
        self.drop()
        self._phase = early_act.Cancel()
        task = asyncio.ensure_future(_clause(got, provider, client, act, self._phase))
        self._slot, self._clause = (wanted, task, time.monotonic()), wanted
        return True

    def _heads(self, text: str) -> bool:
        """A clause opening runs, and `text` still starts with that clause."""
        if self._clause is None or self._slot is None or self._slot[0] != self._clause:
            return False
        got = clauses.lead(task_text(text))
        return got is not None and key(got.clause) == self._clause

    def take_note(self) -> early_clause.Early | None:
        """What the claimed clause opening ran (once), for the task's first turn."""
        note, self._note = self._note, None
        return note

    def running(self, wanted: str) -> bool:
        """An opening for this key is in flight, or finished with a usable result."""
        slot = self._slot
        if slot is None or slot[0] != wanted:
            return False
        task = slot[1]
        if not task.done():
            return True
        return not task.cancelled() and task.exception() is None and task.result() is not None

    def keep_only(self, text: str) -> None:
        """A newer partial: an opening for other words is dropped (the user kept talking)."""
        slot = self._slot
        if slot is not None and slot[0] != key(text) and not self._heads(text):
            self.drop()

    async def claim(self, text: str) -> Opening | None:
        """The early opening when `text` matches it and it finished well, else None (and it is discarded)."""
        slot, self._slot = self._slot, None
        if slot is not None and withheld.has(text):  # plan.md § 9: the final holds a secret: start fresh
            self._slot = slot
            self.drop()
            await self._settle()
            return None
        if slot is None:
            await self._settle()
            return None
        wanted, task, began = slot
        if self._clause is not None:
            await self._claim_clause(task)
            return None
        head_start = int((time.monotonic() - began) * 1000)
        if wanted != key(text) or head_start > MAX_AGE_S * 1000:
            self._cancel(task)
            await self._settle()  # a mismatch starts fresh, after what was opening has landed
            self.misses += 1
            return None
        got: Opening | None
        try:
            got = await asyncio.wait_for(asyncio.shield(task), CLAIM_TIMEOUT_S)
        except Exception:
            task.cancel()
            got = None
        if got is None:
            self.misses += 1
            return None
        self.hits += 1
        got.head_start_ms = head_start
        return got

    async def _claim_clause(self, task: asyncio.Task[Any]) -> None:
        """A clause opening is never the task's first turn: what landed becomes the note; a planner call still
        in flight is cancelled (nothing more opens after the final)."""
        self._clause = None
        if not task.done():
            self._cancel(task)
            await self._settle()
        got = None
        if task.done() and not task.cancelled() and task.exception() is None:
            got = task.result()
        self._note = got if isinstance(got, early_clause.Early) else None
        self.hits += int(self._note is not None)

    def cancel_acts(self) -> None:
        """Housefly started speaking: an early run takes no further step (its opening stays usable)."""
        self._phase.cancel()

    def drop(self) -> None:
        slot, self._slot = self._slot, None
        self._clause = None
        if slot is not None:
            self._cancel(slot[1])
        self._phase.cancel()  # security pass M1: an Esc or a new press stops an early run between steps

    def _cancel(self, task: asyncio.Task[Any]) -> None:
        """Security pass M1/M5: an acting opening is cancelled (no further step; its session halted) but its
        asyncio task is never cancelled mid-step: it is kept so the next claim waits for it to land."""
        acting = self._phase.acting and not task.done()
        self._phase.cancel()
        if acting:
            self._settling.append(task)
        else:
            task.cancel()

    async def _settle(self) -> None:
        settling, self._settling = self._settling, []
        for task in settling:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(asyncio.shield(task), SETTLE_S)


async def _clause(got: clauses.Lead, provider: Any, client: Any, act: Any,
                  phase: early_act.Cancel) -> early_clause.Early | None:  # fmt: skip
    """The quick opening step; when nothing was posted, the clause alone as an early planner opening."""
    stable_at = time.monotonic()
    with contextlib.suppress(Exception):
        quick = await early_clause.run(got.clause, got.name, got.site, client, act, phase, stable_at)
        if quick is not None or provider is None or phase.cancelled:
            return quick
        planned = await _open(got.clause, provider, client, act, phase)
        batch = early_gate.opening_batch(planned.reply.calls) if planned is not None else None
        if planned is not None and planned.ran is not None and batch is not None:
            return early_clause.Early(clause=got.clause, state=planned.state, ran=planned.ran, batch=batch,
                                      stable_at=stable_at)  # fmt: skip
    return None


async def _open(text: str, provider: Any, client: Any, act: Any = None,
                phase: early_act.Cancel | None = None) -> Opening | None:  # fmt: skip
    state = State()
    stable_at = time.monotonic()
    with contextlib.suppress(Exception):
        shot, _ = await capture(client, state)
        if shot is None:
            return None
        tag = new_tag()
        state.fence_tags = (tag,)
        history = provider.new_history(SYSTEM)
        content = withhold(
            CuContent(text=opening(text, shot.result.body.context, tag), image=image_of(shot.result))
        )
        reply = await provider.step(history, content)
        opening_ = Opening(history=history, state=state, reply=reply, tag=tag, head_start_ms=0,
                           stable_at=stable_at)  # fmt: skip
        batch = early_gate.opening_batch(reply.calls) if act is not None else None
        if batch is not None and reply.stop_reason != "refusal":
            phase = phase if phase is not None else early_act.Cancel()
            if phase.cancelled:
                return opening_
            phase.acting = True
            opening_.ran = await act(state, client, batch, phase)  # ADR 0086: each step gated (early_act)
        return opening_
    return None
