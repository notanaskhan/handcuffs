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
"""

import asyncio
import contextlib
import re
import time
from dataclasses import dataclass
from typing import Any

from hc.cu.calls import State, capture, image_of
from hc.cu.prompt import SYSTEM, opening
from hc.observe.fence import new_tag
from hc.providers.computer_use import CuContent, CuTurn

CLAIM_TIMEOUT_S = 30.0
_SPACE = re.compile(r"\s+")
_TRAIL = re.compile(r"[\s.!?,;:…]+$")


def key(text: str) -> str:
    """The comparison key: casefolded, spacing collapsed, trailing punctuation dropped."""
    return _TRAIL.sub("", _SPACE.sub(" ", text.casefold()).strip()) if isinstance(text, str) else ""


@dataclass
class Opening:
    """A first turn done early: the history (with the opening and the reply), the state with its shot, the
    reply, the fence tag the opening used, and how long the early work had been running when claimed."""

    history: Any
    state: State
    reply: CuTurn
    tag: str
    head_start_ms: int


class Prewarm:
    """One per app tree; at most one early opening at a time."""

    def __init__(self) -> None:
        self._slot: tuple[str, asyncio.Task[Opening | None], float] | None = None
        self.hits = 0
        self.misses = 0

    def begin(self, text: str, provider: Any, client: Any) -> bool:
        """Start the early opening for `text`, replacing any earlier one; False when there's nothing to do."""
        wanted = key(text)
        if not wanted or provider is None or client is None:
            return False
        self.drop()
        task = asyncio.ensure_future(_open(text, provider, client))
        self._slot = (wanted, task, time.monotonic())
        return True

    async def claim(self, text: str) -> Opening | None:
        """The early opening when `text` matches it and it finished well, else None (and it is discarded)."""
        slot, self._slot = self._slot, None
        if slot is None:
            return None
        wanted, task, began = slot
        if wanted != key(text):
            task.cancel()
            self.misses += 1
            return None
        head_start = int((time.monotonic() - began) * 1000)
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

    def drop(self) -> None:
        slot, self._slot = self._slot, None
        if slot is not None:
            slot[1].cancel()


async def _open(text: str, provider: Any, client: Any) -> Opening | None:
    state = State()
    with contextlib.suppress(Exception):
        shot, _ = await capture(client, state)
        if shot is None:
            return None
        tag = new_tag()
        state.fence_tags = (tag,)
        history = provider.new_history(SYSTEM)
        content = CuContent(text=opening(text, shot.result.body.context, tag), image=image_of(shot.result))
        reply = await provider.step(history, content)
        return Opening(history=history, state=state, reply=reply, tag=tag, head_start_ms=0)
    return None
