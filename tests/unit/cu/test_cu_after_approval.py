"""Phase A (ADR 0068 amendment 2026-12-24): the approved step after the user answered Housefly's card waits
for a short quiet instead of being refused `user_active`; bounded inside the step's ticket life."""

import time

import pytest

from hc.cu import yield_wait
from hc.safety.tickets import TICKET_TTL_NS


class Replies:
    def __init__(self, at: float | None) -> None:
        self.user_at = at


pytestmark = [pytest.mark.asyncio, pytest.mark.timing]  # real (short) waits on the monotonic clock


async def test_no_recent_input_does_not_wait() -> None:
    start = time.monotonic()
    await yield_wait.after_approval(Replies(None), lambda: False)
    assert time.monotonic() - start < 0.05


async def test_recent_input_waits_for_a_short_quiet() -> None:
    start = time.monotonic()
    await yield_wait.after_approval(Replies(time.monotonic()), lambda: False)
    took = time.monotonic() - start
    assert yield_wait.APPROVED_IDLE_S - 0.05 <= took < yield_wait.APPROVED_MAX_S + 0.1


async def test_the_wait_is_bounded_and_a_stop_ends_it() -> None:
    replies = Replies(time.monotonic())
    start = time.monotonic()

    def busy() -> bool:
        replies.user_at = time.monotonic()  # the user keeps moving
        return False

    await yield_wait.after_approval(replies, busy)
    assert time.monotonic() - start < yield_wait.APPROVED_MAX_S + 0.1
    assert yield_wait.APPROVED_MAX_S * 1e9 < TICKET_TTL_NS / 2
    start = time.monotonic()
    await yield_wait.after_approval(Replies(time.monotonic()), lambda: True)
    assert time.monotonic() - start < 0.05
