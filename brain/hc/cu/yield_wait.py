"""vision-p2 (ADR 0076, design note § 5): the user's own input wins, and the agent never fights it.

The client refuses every `input` while the user is active (`user_active`: any input of theirs in the last
250 ms; it also aborts a step part way) and sends `user_activity` while they move, click or type. The brain
pauses on either: no further step is gated or posted, the step panel shows "Paused — you're using the Mac",
and the loop waits until no `user_activity` has come for RESUME_IDLE_S, then goes on from a fresh screenshot.
A stop ends the wait at once; a pause longer than PAUSE_MAX_S ends the task as paused (today's ending).
"""

import asyncio
import json
import time
from collections.abc import Callable
from typing import Any

ACTIVE_S = 0.4  # the client sends user_activity at most every 250 ms while the user is active
RESUME_IDLE_S = 1.5  # human 2026-12-23: resume after ~1.5 s idle
PAUSE_MAX_S = 120.0
POLL_S = 0.05


def active(replies: Any, now: float | None = None) -> bool:
    """The user produced input within ACTIVE_S (per the client's `user_activity`)."""
    at = getattr(replies, "user_at", None)
    if at is None:
        return False
    return bool((time.monotonic() if now is None else now) - at < ACTIVE_S)


async def until_idle(replies: Any, stopped: Callable[[], bool], *, idle_s: float | None = None,
                     max_s: float | None = None) -> bool:  # fmt: skip
    """True once the user has been idle for `idle_s` (RESUME_IDLE_S), counted from the later of the pause and
    their last input; False on a stop or after `max_s` (PAUSE_MAX_S)."""
    idle_s = RESUME_IDLE_S if idle_s is None else idle_s
    max_s = PAUSE_MAX_S if max_s is None else max_s
    start = time.monotonic()
    while True:
        now = time.monotonic()
        if stopped():
            return False
        if now - start >= max_s:
            return False
        at = getattr(replies, "user_at", None)
        since = now - max(start, at if at is not None else start)
        if since >= idle_s:
            return True
        await asyncio.sleep(POLL_S)


def yield_record(agent: str, app: str) -> str:
    """The step panel's pause line (hc.app.progress turns it into progress kind `paused`)."""
    return json.dumps({"event": "yield", "agent": agent, "app": app}, sort_keys=True, ensure_ascii=True,
                      separators=(",", ":"))  # fmt: skip
