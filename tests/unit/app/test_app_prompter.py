"""F153 T2b, T2d, T3a, R2, R3: the AppPrompter in the real ConfirmQueue (docs/sprints/F153.md § 3, Rev 2).

Every case runs through `ConfirmQueue.submit` with a FakeAsyncClock; the app is played by `view()` / `reply()`
messages handed to the prompter, the way `AppTasks.on_confirm` does."""

import asyncio
import re
from pathlib import Path
from typing import Any

import pytest

from hc.app.prompter import ARM_S, STALE, AppPrompter, new_card_id
from hc.safety.tiers import Proceed
from hc.session.confirm import ConfirmQueue
from hc.session.confirm_types import (
    COUNTDOWN_S,
    SHOW_LIMIT_S,
    TIMEOUT_S,
    Approved,
    Cancelled,
    CancelReason,
    ConfirmResult,
    HeadsUpApproved,
)
from unit.app.confirm_support import TASK, Lines, heads_up_request, put_request, reply, view
from unit.session.support import FakeAsyncClock, settle

pytestmark = pytest.mark.asyncio


class Rig:
    def __init__(self, stopped: bool = False) -> None:
        self.clock = FakeAsyncClock()
        self.lines = Lines()
        self.errors: list[str] = []
        self.stopped = stopped
        self.prompter = AppPrompter(send=self.lines, clock=self.clock, task=TASK,
                                    stopped=lambda: self.stopped, err=self.errors.append)  # fmt: skip
        self.queue = ConfirmQueue(self.prompter, clock=self.clock)
        self.prompter.waiting = lambda: self.queue.waiting

    async def ask(self, request: Any) -> asyncio.Task[ConfirmResult]:
        task = asyncio.create_task(self.queue.submit(request))
        await settle()
        return task

    async def shown(self, card: str | None = None, at: float = 0.0) -> str:
        card = card or self.lines.card()
        self.clock.advance(at)
        self.prompter.on_view(view(card))
        await settle()
        return card

    async def answer(self, card: str, answer: str = "yes", after: float = ARM_S, **ids: str) -> None:
        self.clock.advance(after)
        self.prompter.on_reply(reply(card, answer, **ids))
        await settle()


async def test_yes_after_shown_and_the_dwell_approves_with_one_show_and_one_close() -> None:
    r = Rig()
    task = await r.ask(put_request())
    card = await r.shown()
    await r.answer(card)
    assert task.result() == Approved("act_1", "dec_1")
    assert r.lines.types() == ["confirm_show", "confirm_close"]
    assert r.lines.closes() == [{"card": card, "reason": "approved"}]
    assert r.prompter.active is None


@pytest.mark.parametrize(("answer", "result", "reason"), [
    ("no", Cancelled(CancelReason.DECLINED), "declined"),
    ("cancel", Cancelled(CancelReason.DECLINED), "declined"),
    ("expired", Cancelled(CancelReason.TIMEOUT), "timeout"),
    ("now", Cancelled(CancelReason.OTHER_INPUT), "now"),
])  # fmt: skip
async def test_other_answers_cancel(answer: str, result: Cancelled, reason: str) -> None:
    r = Rig()
    task = await r.ask(put_request())
    card = await r.shown()
    await r.answer(card, answer)
    assert task.result() == result and r.lines.closes()[0]["reason"] == reason


# --- the reply rules, in order (r6 > r5 > r1 > r2 > r3 > r4) ------------------------------------------------


async def test_r1_a_reply_for_an_unknown_card_cancels_the_active_one() -> None:  # mutant M5
    r = Rig()
    task = await r.ask(put_request())
    await r.shown()
    await r.answer(new_card_id())
    assert task.result() == Cancelled(CancelReason.OTHER)


@pytest.mark.parametrize("ids", [{"action_id": "act_2"}, {"decision_id": "dec_2"}])
async def test_r2_mismatched_ids_cancel(ids: dict[str, str]) -> None:  # mutant M6
    r = Rig()
    task = await r.ask(put_request())
    card = await r.shown()
    await r.answer(card, **ids)
    assert task.result() == Cancelled(CancelReason.OTHER)


async def test_r3_a_reply_before_shown_cancels() -> None:  # mutant M7
    r = Rig()
    task = await r.ask(put_request())
    await r.answer(r.lines.card(), after=5.0)
    assert task.result() == Cancelled(CancelReason.OTHER)


async def test_r3_a_reply_while_hidden_cancels() -> None:
    r = Rig()
    task = await r.ask(put_request())
    card = await r.shown()
    r.prompter.on_view(view(card, "hidden"))
    await r.answer(card, after=1.0)
    assert task.result() == Cancelled(CancelReason.OTHER)


async def test_r4_the_dwell_is_enforced_by_the_brain() -> None:  # mutant M8
    early = Rig()
    task = await early.ask(put_request())
    card = await early.shown()
    await early.answer(card, after=ARM_S - 0.01)
    assert task.result() == Cancelled(CancelReason.OTHER)
    on_time = Rig()
    task = await on_time.ask(put_request())
    card = await on_time.shown()
    await on_time.answer(card, after=ARM_S)
    assert task.result() == Approved("act_1", "dec_1")


async def test_r4_no_is_never_held_back_by_the_dwell() -> None:
    r = Rig()
    task = await r.ask(put_request())
    card = await r.shown()
    await r.answer(card, "no", after=0.0)
    assert task.result() == Cancelled(CancelReason.DECLINED)


async def test_r5_a_second_reply_for_the_same_card_is_ignored() -> None:
    r = Rig()
    task = await r.ask(put_request())
    card = await r.shown()
    r.prompter.on_reply(reply(card, "no"))
    r.prompter.on_reply(reply(card, "yes"))
    await settle()
    assert task.result() == Cancelled(CancelReason.DECLINED)


async def test_r6_a_retired_reply_leaves_the_active_card_untouched() -> None:  # Rev 2 R2, mutants M9/M37
    r = Rig()
    first = await r.ask(put_request(1, turn="trn_1"))
    old = await r.shown()
    await r.answer(old, "yes")
    assert first.result() == Approved("act_1", "dec_1")
    second = await r.ask(put_request(2, turn="trn_2"))
    card = await r.shown()
    await r.answer(old, "yes", after=1.0)  # the retired card: dropped
    assert not second.done() and r.errors == [STALE]
    await r.answer(card, "yes", after=0.0, action_id="act_2", decision_id="dec_2")
    assert second.result() == Approved("act_2", "dec_2")


async def test_a_view_for_another_card_never_changes_the_active_one() -> None:  # Rev 2 R2, mutant M38
    r = Rig()
    first = await r.ask(put_request(1, turn="trn_1"))
    old = await r.shown()
    await r.answer(old, "no")
    assert first.done()
    second = await r.ask(heads_up_request(2, turn="trn_2"))
    card = await r.shown()
    r.prompter.on_view(view(old, "hidden"))  # retired
    r.prompter.on_view(view(new_card_id(), "hidden"))  # unknown
    await settle()
    r.clock.advance(COUNTDOWN_S)
    await settle()
    assert second.result() == HeadsUpApproved("act_2", "dec_2", Proceed.EXPIRY)
    assert card != old


async def test_a_reply_with_nothing_active_is_dropped() -> None:
    r = Rig()
    r.prompter.on_reply(reply(new_card_id()))
    assert r.errors == [STALE] and r.lines.raw == []


# --- shown, hidden and shown again (Rev 2 R3) ---------------------------------------------------------------


async def test_r4_is_measured_from_the_latest_shown() -> None:  # mutant M39
    early = Rig()
    task = await early.ask(put_request())
    card = await early.shown()
    early.clock.advance(1.0)
    early.prompter.on_view(view(card, "hidden"))
    await early.shown(card, at=1.0)
    await early.answer(card, after=0.3)
    assert task.result() == Cancelled(CancelReason.OTHER)
    late = Rig()
    task = await late.ask(put_request())
    card = await late.shown()
    late.clock.advance(1.0)
    late.prompter.on_view(view(card, "hidden"))
    await late.shown(card, at=1.0)
    await late.answer(card, after=0.5)
    assert task.result() == Approved("act_1", "dec_1")


async def test_a_must_card_not_shown_in_time_cancels() -> None:
    r = Rig()
    task = await r.ask(put_request())
    r.clock.advance(SHOW_LIMIT_S)
    await settle()
    assert task.result() == Cancelled(CancelReason.OTHER) and r.lines.closes()[0]["reason"] == "cancelled"


async def test_must_timeout_and_its_close() -> None:
    r = Rig()
    task = await r.ask(put_request())
    await r.shown()
    r.clock.advance(TIMEOUT_S)
    await settle()
    assert task.result() == Cancelled(CancelReason.TIMEOUT) and r.lines.closes()[0]["reason"] == "timeout"


# --- heads-up (T2d) -----------------------------------------------------------------------------------------


async def test_heads_up_silence_while_visible_goes_ahead() -> None:

    r = Rig()
    task = await r.ask(heads_up_request())
    assert r.lines.shows()[0]["tier"] == "heads_up"
    r.clock.advance(1.0)  # the countdown has not started: nothing shown yet
    await settle()
    assert not task.done()
    await r.shown()
    r.clock.advance(COUNTDOWN_S)
    await settle()
    assert task.result() == HeadsUpApproved("act_1", "dec_1", Proceed.EXPIRY)
    assert r.lines.closes()[0]["reason"] == "expiry"


async def test_heads_up_hidden_once_never_goes_ahead() -> None:  # mutants M10, M40
    r = Rig()
    task = await r.ask(heads_up_request())
    card = await r.shown()
    r.clock.advance(1.0)
    r.prompter.on_view(view(card, "hidden"))
    await r.shown(card, at=0.2)
    r.clock.advance(COUNTDOWN_S)
    await settle()
    assert task.result() == Cancelled(CancelReason.OTHER)


async def test_heads_up_countdown_starts_at_the_apps_shown() -> None:  # mutant M11
    r = Rig()
    task = await r.ask(heads_up_request())
    r.clock.advance(SHOW_LIMIT_S)
    await settle()
    assert task.result() == Cancelled(CancelReason.OTHER)  # never shown: never goes ahead


async def test_heads_up_now_after_the_dwell() -> None:

    r = Rig()
    task = await r.ask(heads_up_request())
    card = await r.shown()
    await r.answer(card, "now")
    assert task.result() == HeadsUpApproved("act_1", "dec_1", Proceed.NOW)
    early = Rig()
    task = await early.ask(heads_up_request())
    card = await early.shown()
    await early.answer(card, "now", after=0.1)
    assert task.result() == Cancelled(CancelReason.OTHER)


async def test_heads_up_client_expired_and_yes_cancel() -> None:
    for answer in ("expired", "yes"):
        r = Rig()
        task = await r.ask(heads_up_request())
        card = await r.shown()
        await r.answer(card, answer)
        assert task.result() == Cancelled(CancelReason.OTHER_INPUT)


# --- the queue: one at a time, with a count (T3a), and stop (T4) --------------------------------------------


async def test_three_pending_are_shown_one_at_a_time_in_order_with_a_count() -> None:
    r = Rig()
    tasks = [asyncio.create_task(r.queue.submit(put_request(n, turn=f"trn_{n}"))) for n in (1, 2, 3)]
    await settle()
    assert [s["waiting"] for s in r.lines.shows()] == [2]
    for n, waiting in ((1, 1), (2, 0)):
        card = await r.shown()
        await r.answer(card, action_id=f"act_{n}", decision_id=f"dec_{n}")
        assert [s["action_id"] for s in r.lines.shows()][-1] == f"act_{n + 1}"
        assert r.lines.shows()[-1]["waiting"] == waiting
    card = await r.shown()
    await r.answer(card, action_id="act_3", decision_id="dec_3")
    assert [t.result() for t in tasks] == [Approved(f"act_{n}", f"dec_{n}") for n in (1, 2, 3)]
    assert r.lines.types() == ["confirm_show", "confirm_close"] * 3


async def test_stop_closes_the_active_card_as_stopped_and_never_shows_the_queued_ones() -> None:  # M12
    r = Rig()
    tasks = [asyncio.create_task(r.queue.submit(put_request(n, turn=f"trn_{n}"))) for n in (1, 2)]
    await settle()
    await r.shown()
    r.stopped = True
    r.queue.cancel_all()
    await settle()
    assert [t.result() for t in tasks] == [Cancelled(CancelReason.STOPPED)] * 2
    assert r.lines.types() == ["confirm_show", "confirm_close"]
    assert r.lines.closes()[0]["reason"] == "stopped"


async def test_notice_sends_nothing_and_visible_needs_an_active_shown_card() -> None:  # R14 e
    r = Rig()
    r.prompter.notice("Confirmation cancelled.")
    assert r.lines.raw == [] and r.prompter.visible() is False
    await r.ask(heads_up_request())
    assert r.prompter.visible() is False
    await r.shown()
    assert r.prompter.visible() is True
    r.stopped = True
    assert r.prompter.visible() is False


async def test_card_ids_are_fresh() -> None:
    ids = {new_card_id() for _ in range(200)}
    assert len(ids) == 200 and all(len(i) == 24 and i.startswith("cnf_") for i in ids)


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
