"""Phase A (ADR 0081 and its security pass): the user's own words for the running task -> GateContext.asked.

- `begin(session, task, reader)` at task start (hc.session.run_once.run_turn): `asked` is NOTHING (cards)
  and the Fast-role read of the task words starts in the background (hc.session.asked_read), so it runs while
  the first screenshot is taken.
- `ready(session)` (the vision loop, before each model step) awaits that read (bounded by the reader's own
  timeout) and stores `hc.safety.asked.from_reply`; a missing reader, a failure or a timeout stays NOTHING.
- `add(session, *follow_ups)`: more words; a hold or negation in them removes every asked send at once
  (hc.safety.asked.held), and a fresh read starts.
- `spent(session)`: one asked send was posted (the budget shrinks; at 0 the card returns).
- `taint(session)`: a typed recipient named nobody the user named (hc.cu.recipient): no more asked sends.

`_store` is the one registered gate-context store site (tests/guardrails/action_paths.py FED_STORE_SITES):
only `replace(session.ctx, asked=...)`. Model text and screen text never reach the read: only the task text
and the user's follow-ups do (carried model summaries cut, hc.safety.asked.user_words).
"""

import asyncio
import contextlib
import weakref
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from hc.safety.asked import NOTHING, AskedFacts, from_reply, held, own_words, words_of

if TYPE_CHECKING:
    from hc.session.session import Session


@dataclass
class _State:
    reader: Any = None
    base: AskedFacts = NOTHING
    used: int = 0
    tainted: bool = False
    pending: asyncio.Task[object | None] | None = None
    pending_words: tuple[str, ...] = ()


_STATES: weakref.WeakKeyDictionary[Any, _State] = weakref.WeakKeyDictionary()


def _state(session: Session) -> _State:
    state = _STATES.get(session)
    if state is None:
        state = _STATES[session] = _State()
    return state


def _store(session: Session) -> None:
    state = _state(session)
    asked = state.base.without_sends() if state.tainted else state.base.spent(state.used)
    session.ctx = replace(session.ctx, asked=asked)


def _start(session: Session) -> None:
    state = _state(session)
    words = words_of(session.heard)
    if state.pending is not None:
        state.pending.cancel()
    state.pending, state.pending_words = None, words
    if state.reader is None or not words or held(words):
        return
    # re-check MEDIUM: the model reads only this task's new words; a carried previous task never grants a send
    own = tuple(w for t in session.heard for w in own_words(t))
    if not any(w.strip() for w in own):
        return
    with contextlib.suppress(RuntimeError):  # no running loop: no read (fail closed)
        state.pending = asyncio.get_running_loop().create_task(
            state.reader.read(own, session.agent.id, session.tag)
        )


def begin(session: Session, task: str, reader: Any = None) -> None:
    session.heard = [task] if isinstance(task, str) else []
    _STATES[session] = _State(reader=reader)
    _store(session)
    _start(session)


def add(session: Session, *texts: str) -> None:
    said = [t for t in texts if isinstance(t, str)]
    if not said:
        return
    session.heard = [*session.heard, *said]
    state = _state(session)
    if held(words_of(session.heard)):
        state.base = state.base.without_sends()  # the override acts at once
    _store(session)
    _start(session)


async def ready(session: Session) -> None:
    state = _state(session)
    task = state.pending
    if task is None:
        return
    try:
        reply = await asyncio.shield(task)
    except asyncio.CancelledError:
        if not task.cancelled():
            raise
        return
    except Exception:
        reply = None
    if state.pending is not task:
        return  # newer words started a newer read
    state.pending = None
    state.base = from_reply(reply, state.pending_words)
    _store(session)


def spent(session: Session) -> None:
    _state(session).used += 1
    _store(session)


def taint(session: Session) -> None:
    _state(session).tainted = True
    _store(session)


__all__ = ["add", "begin", "ready", "spent", "taint"]
