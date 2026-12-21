"""F153 AppPrompter in the tree: the app's arming against the brain's dwell (R14 b), retired card ids for the
tree's lifetime (security review LOW), T3c, and `StopSwitch.unregister_queue` (R14 c). Split out of
test_app_prompter.py (file size limit)."""

import asyncio
import re
from pathlib import Path

import pytest

from hc.app.prompter import ARM_S, STALE, AppPrompter
from hc.session.confirm import ConfirmQueue
from hc.session.confirm_types import Approved, Cancelled, CancelReason
from unit.app.confirm_support import TASK, Lines, put_request, reply, view
from unit.app.test_app_prompter import Rig
from unit.session.support import FakeAsyncClock, settle

pytestmark = pytest.mark.asyncio


async def test_the_apps_arming_is_above_the_brains_dwell() -> None:  # R14 b
    """The app arms its buttons at ARM_MS (Swift, ConfirmCardModel.armSeconds); the brain refuses a yes/now
    before ARM_S. The app's margin (>= 100 ms) covers the channel, so an accepted click is never refused."""
    swift = Path(__file__).parents[3] / "app/Sources/HCAppCore/ConfirmCardModel.swift"
    found = re.search(r"static let armSeconds = ([0-9.]+)", swift.read_text())
    assert found is not None and float(found.group(1)) >= ARM_S + 0.1


async def test_a_late_reply_from_the_last_task_never_cancels_the_next_tasks_card() -> None:  # review LOW
    """Retired card ids belong to the tree (AppTasks), so task 2's prompter knows task 1's cards."""
    clock = FakeAsyncClock()
    retired: set[str] = set()
    lines = Lines()
    errors: list[str] = []

    def prompter() -> AppPrompter:
        return AppPrompter(send=lines, clock=clock, task=TASK, stopped=lambda: False, err=errors.append,
                           retired=retired)  # fmt: skip

    first = prompter()
    task = asyncio.create_task(ConfirmQueue(first, clock=clock).submit(put_request()))
    await settle()
    old = lines.card()
    first.on_view(view(old))
    first.on_reply(reply(old, "no"))
    await settle()
    assert task.result() == Cancelled(CancelReason.DECLINED)
    second = prompter()
    task = asyncio.create_task(ConfirmQueue(second, clock=clock).submit(put_request(2)))
    await settle()
    card = lines.card()
    second.on_view(view(card))
    second.on_reply(reply(old, "yes"))  # task 1's card, late
    await settle()
    assert not task.done() and errors == [STALE]
    clock.advance(ARM_S)
    second.on_reply(reply(card, "yes", action_id="act_2", decision_id="dec_2"))
    await settle()
    assert task.result() == Approved("act_2", "dec_2")


async def test_a_decline_closes_the_turns_other_cards_which_are_never_shown() -> None:  # T3c
    r = Rig()
    first = asyncio.create_task(r.queue.submit(put_request(1, turn="trn_1")))
    second = asyncio.create_task(r.queue.submit(put_request(2, turn="trn_1")))
    other = asyncio.create_task(r.queue.submit(put_request(3, turn="trn_2")))
    await settle()
    card = await r.shown()
    await r.answer(card, "no", after=0.0)
    assert first.result() == Cancelled(CancelReason.DECLINED)
    assert second.result() == Cancelled(CancelReason.DECLINED)  # same turn: closed, never shown
    shown = [s["action_id"] for s in r.lines.shows()]
    assert shown == ["act_1", "act_3"] and not other.done()  # the other turn's card comes next
    r.queue.cancel_all()
    await settle()


async def test_unregister_queue_takes_a_queue_out_of_the_stop() -> None:  # R14 c, direct
    from hc.session.stop import StopSwitch

    switch = StopSwitch()
    kept, gone = Rig(), Rig()
    switch.register_queue(kept.queue, lambda _: None)
    switch.register_queue(gone.queue, lambda _: None)
    switch.unregister_queue(gone.queue)
    switch.unregister_queue(gone.queue)  # unknown now: ignored
    task = asyncio.create_task(gone.queue.submit(put_request()))
    await settle()
    switch.stop("button")
    await settle()
    assert kept.queue.idle and not task.done()  # the unregistered queue was not cancelled by the stop
    gone.queue.cancel_all()
    await settle()
    assert task.result() == Cancelled(CancelReason.STOPPED)
