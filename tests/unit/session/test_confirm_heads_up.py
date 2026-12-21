"""F044: the heads-up tier in the queue (docs/sprints/F044.md § 3-4, rev 2 items 1-3, 5; fake clock)."""

import asyncio
import inspect
from collections.abc import Callable
from pathlib import Path

import pytest

import hc
from hc.safety.risk import REVERSIBLE
from hc.safety.tiers import Proceed, Tier
from hc.session.confirm import (
    COUNTDOWN_S,
    SHOW_LIMIT_S,
    TIMEOUT_S,
    Approved,
    Cancelled,
    CancelReason,
    ConfirmQueue,
    ConfirmResult,
    HeadsUpApproved,
    LoopClock,
    NoAnswer,
    TurnOutcome,
)
from hc.session.confirm_render import HEADER, HEADS_UP_HEADER, HEADS_UP_NOTICES, HEADS_UP_PROMPT
from hc.session.confirm_terminal import TerminalPrompter
from hc.session.confirm_types import JUMP_SLACK_S
from unit.session.support import HANG, FakeAsyncClock, Script, ScriptedPrompter, heads_up, request, settle

pytestmark = pytest.mark.asyncio
OTHER = Cancelled(CancelReason.OTHER)
EXPIRY = HeadsUpApproved(action_id="act_1", decision_id="dec_1", by=Proceed.EXPIRY)
NOW = HeadsUpApproved(action_id="act_1", decision_id="dec_1", by=Proceed.NOW)


def setup(
    answers: list[object], **kw: Callable[[], bool]
) -> tuple[ConfirmQueue, ScriptedPrompter, FakeAsyncClock]:
    clock = FakeAsyncClock()
    prompter = ScriptedPrompter(answers, **kw)
    return ConfirmQueue(prompter, clock=clock), prompter, clock


async def at(clock: FakeAsyncClock, seconds: float) -> None:
    """Move the fake clock to `seconds` and let every task run."""
    await settle()
    clock.advance(seconds - clock.now)
    await settle()


# --- the request can't claim the tier for a must rule (rev 2 item 1) --------------------------------------


@pytest.mark.parametrize(
    "rules", [(), ("always_confirm.send",), (REVERSIBLE, "name_floor.send"), ("risk.unsure",)]
)
async def test_heads_up_request_needs_only_heads_up_rules(rules: tuple[str, ...]) -> None:
    with pytest.raises(ValueError):
        request(rule_ids=rules, tier=Tier.HEADS_UP)


async def test_tier_is_must_by_default_and_must_be_a_tier() -> None:
    assert request().tier is Tier.MUST and heads_up().tier is Tier.HEADS_UP
    with pytest.raises(TypeError):
        request(rule_ids=(REVERSIBLE,), tier="heads_up")  # type: ignore[arg-type]


# --- feature test steps ------------------------------------------------------------------------------------


async def test_no_input_proceeds_after_three_seconds_fake_time() -> None:
    queue, prompter, clock = setup([HANG])
    task = asyncio.create_task(queue.submit(heads_up()))
    await at(clock, COUNTDOWN_S - 0.01)
    assert not task.done()
    await at(clock, COUNTDOWN_S)
    assert task.done() and task.result() == EXPIRY
    assert task.result().turn_outcome is TurnOutcome.PROCEED
    assert task.result().planner_feedback() == "went ahead after the heads-up"
    assert prompter.cancelled == 1 and prompter.active == 0 and clock.sleepers == 0
    assert prompter.notices == [HEADS_UP_NOTICES[Proceed.EXPIRY]]
    assert HEADS_UP_HEADER in prompter.shown[0] and HEADS_UP_PROMPT in prompter.shown[0]


@pytest.mark.parametrize(
    ("line", "reason"),
    [(b"\n", CancelReason.DECLINED), (b"n\n", CancelReason.DECLINED), (b"N\n", CancelReason.DECLINED),
     (b"c\n", CancelReason.OTHER_INPUT), (b"cancel\n", CancelReason.OTHER_INPUT),
     (b"now\n", CancelReason.OTHER_INPUT), (b" y\n", CancelReason.OTHER_INPUT),
     (b"yes\n", CancelReason.OTHER_INPUT), (b"y\r", CancelReason.OTHER_INPUT),
     (b"y y\n", CancelReason.OTHER_INPUT), (NoAnswer.EOF, CancelReason.OTHER_INPUT),
     (b"y", CancelReason.OTHER_INPUT), (b"n", CancelReason.OTHER_INPUT), (b"", CancelReason.OTHER_INPUT),
     (NoAnswer.TOO_LONG, CancelReason.OTHER_INPUT), (NoAnswer.EARLY, CancelReason.OTHER_INPUT),
     (NoAnswer.UNAVAILABLE, CancelReason.OTHER)],
)  # fmt: skip
async def test_cancel_cancels_and_nothing_proceeds_later(line: object, reason: CancelReason) -> None:
    queue, prompter, clock = setup([line])
    task = asyncio.create_task(queue.submit(heads_up()))
    await at(clock, 0.5)
    assert task.done() and task.result() == Cancelled(reason)
    await at(clock, 10 * COUNTDOWN_S)
    assert task.result() == Cancelled(reason) and clock.sleepers == 0
    assert task.result().turn_outcome is TurnOutcome.DECLINED
    assert all("went ahead" not in n for n in prompter.notices)


@pytest.mark.parametrize("line", [b"y\n", b"Y\n"])
async def test_now_proceeds_immediately(line: bytes) -> None:
    answer: asyncio.Future[object] = asyncio.get_running_loop().create_future()
    queue, prompter, clock = setup([answer])
    task = asyncio.create_task(queue.submit(heads_up()))
    await at(clock, 0.5)
    answer.set_result(line)
    await settle()
    assert task.done() and task.result() == NOW and clock.now == 0.5
    assert task.result().planner_feedback() == "user said go ahead now"
    assert prompter.notices == [HEADS_UP_NOTICES[Proceed.NOW]] and clock.sleepers == 0


async def test_an_answer_wins_a_tie_with_the_countdown() -> None:
    answer: asyncio.Future[object] = asyncio.get_running_loop().create_future()
    queue, _, clock = setup([answer])
    task = asyncio.create_task(queue.submit(heads_up()))
    await at(clock, COUNTDOWN_S - 0.5)
    answer.set_result(b"\n")
    clock.advance(0.5)  # the countdown and the Cancel land in the same tick
    await settle()
    assert task.result() == Cancelled(CancelReason.DECLINED)


# --- shown() (rev 2 item 2) --------------------------------------------------------------------------------


async def test_countdown_starts_when_the_card_is_shown() -> None:
    clock = FakeAsyncClock()

    async def late(shown: Callable[[], None]) -> object:
        await clock.sleep(1.5)
        shown()
        await asyncio.get_running_loop().create_future()
        return None

    queue = ConfirmQueue(ScriptedPrompter([Script(late)]), clock=clock)
    task = asyncio.create_task(queue.submit(heads_up()))
    await at(clock, 1.5)
    await at(clock, 1.5 + COUNTDOWN_S - 0.01)
    assert not task.done()
    await at(clock, 1.5 + COUNTDOWN_S)
    assert task.result() == EXPIRY


async def test_never_shown_cancels_at_the_show_limit() -> None:
    clock = FakeAsyncClock()

    async def never(shown: Callable[[], None]) -> object:
        await asyncio.get_running_loop().create_future()
        return None

    prompter = ScriptedPrompter([Script(never)])
    queue = ConfirmQueue(prompter, clock=clock)
    task = asyncio.create_task(queue.submit(heads_up()))
    await at(clock, SHOW_LIMIT_S - 0.01)
    assert not task.done()
    await at(clock, SHOW_LIMIT_S)
    assert task.result() == OTHER and prompter.cancelled == 1
    await at(clock, 30.0)
    assert task.result() == OTHER and clock.sleepers == 0


@pytest.mark.parametrize("line", [b"y\n", b"\n"])
async def test_an_answer_before_shown_cancels_even_y(line: bytes) -> None:
    async def early(shown: Callable[[], None]) -> object:
        return line

    queue, _, clock = setup([Script(early)])
    task = asyncio.create_task(queue.submit(heads_up()))
    await at(clock, 0.1)
    assert task.result() == OTHER


async def test_shown_is_one_shot() -> None:
    clock = FakeAsyncClock()

    async def twice(shown: Callable[[], None]) -> object:
        shown()
        await clock.sleep(2.0)
        shown()  # does not restart the countdown
        await asyncio.get_running_loop().create_future()
        return None

    queue = ConfirmQueue(ScriptedPrompter([Script(twice)]), clock=clock)
    task = asyncio.create_task(queue.submit(heads_up()))
    await at(clock, 2.0)
    await at(clock, COUNTDOWN_S)
    assert task.result() == EXPIRY


async def test_a_previous_prompts_shown_does_nothing() -> None:
    clock = FakeAsyncClock()

    async def never(shown: Callable[[], None]) -> object:
        await asyncio.get_running_loop().create_future()
        return None

    prompter = ScriptedPrompter([b"y\n", Script(never)])
    queue = ConfirmQueue(prompter, clock=clock)
    first = await queue.submit(heads_up(1))
    assert first == NOW
    task = asyncio.create_task(queue.submit(heads_up(2)))
    await at(clock, 0.5)
    prompter.shown_callbacks[0]()  # the first prompt's shown(), after it returned
    await at(clock, SHOW_LIMIT_S)
    assert task.result() == OTHER


# --- confirm(): request tier and result type (rev 2 item 3) ------------------------------------------------


async def test_heads_up_result_for_a_must_request_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    from unit.session.test_confirm_heads_up_tickets import decided, request_for

    queue, _, _ = setup([])
    d, claims = decided(Tier.MUST)
    for wrong in (HeadsUpApproved(d.action_id, d.decision_id, Proceed.EXPIRY), object()):

        async def submit(_: object, result: object = wrong) -> object:
            return result

        monkeypatch.setattr(queue, "submit", submit)
        assert await queue.confirm(d, request_for(d), claims, waited=lambda: None) == OTHER
    h, claims = decided(Tier.HEADS_UP)
    for wrong in (Approved(h.action_id, h.decision_id), object()):

        async def submit2(_: object, result: object = wrong) -> object:
            return result

        monkeypatch.setattr(queue, "submit", submit2)
        assert await queue.confirm(h, request_for(h), claims, waited=lambda: None) == OTHER


# --- stop, withdraw, FIFO, turn ----------------------------------------------------------------------------


async def test_stop_during_the_countdown_cancels() -> None:
    queue, prompter, clock = setup([HANG])
    task = asyncio.create_task(queue.submit(heads_up()))
    await at(clock, 1.0)
    queue.cancel_all()
    await settle()
    assert task.result() == Cancelled(CancelReason.STOPPED)
    await at(clock, 10.0)
    assert task.result() == Cancelled(CancelReason.STOPPED)
    assert prompter.cancelled == 1 and prompter.active == 0 and clock.sleepers == 0


async def test_withdraw_during_the_countdown_leaks_nothing() -> None:
    queue, prompter, clock = setup([HANG])
    task = asyncio.create_task(queue.submit(heads_up()))
    await at(clock, 1.0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await settle()
    assert prompter.cancelled == 1 and prompter.active == 0 and clock.sleepers == 0 and queue.idle
    pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    assert pending == []


async def test_heads_up_waits_its_turn_behind_a_must_prompt() -> None:
    must_answer: asyncio.Future[object] = asyncio.get_running_loop().create_future()
    queue, prompter, clock = setup([must_answer, HANG])
    must = asyncio.create_task(queue.submit(request(9)))
    later = asyncio.create_task(queue.submit(heads_up(1)))
    await at(clock, 5.0)
    assert len(prompter.shown) == 1 and HEADER in prompter.shown[0]
    must_answer.set_result(b"y\n")
    await settle()
    assert isinstance(must.result(), Approved)
    await at(clock, 5.0 + COUNTDOWN_S - 0.01)
    assert not later.done()
    await at(clock, 5.0 + COUNTDOWN_S)
    assert later.result() == EXPIRY


async def test_a_cancel_drops_the_agents_other_requests_from_that_turn() -> None:
    queue, prompter, clock = setup([b"\n", HANG])
    first = asyncio.create_task(queue.submit(heads_up(1)))
    second = asyncio.create_task(queue.submit(heads_up(2)))
    await at(clock, 0.5)
    assert first.result() == Cancelled(CancelReason.DECLINED)
    assert second.result() == Cancelled(CancelReason.DECLINED) and len(prompter.shown) == 1


# --- expiry re-checks (rev 2 item 5, optional clock jump) --------------------------------------------------


async def test_terminal_gone_at_expiry_cancels() -> None:
    clock = FakeAsyncClock()
    queue = ConfirmQueue(ScriptedPrompter([HANG], visible=lambda: clock.now < 1.0), clock=clock)
    task = asyncio.create_task(queue.submit(heads_up()))
    await at(clock, COUNTDOWN_S)
    assert task.result() == OTHER


async def test_a_clock_jump_past_the_countdown_cancels() -> None:
    queue, _, clock = setup([HANG])
    task = asyncio.create_task(queue.submit(heads_up()))
    await at(clock, 30.0)  # e.g. resumed after Ctrl-Z: the countdown never really ran on screen
    assert task.result() == OTHER


async def test_must_tier_never_proceeds_on_silence() -> None:
    queue, prompter, clock = setup([HANG])
    task: asyncio.Task[ConfirmResult] = asyncio.create_task(queue.submit(request(rule_ids=(REVERSIBLE,))))
    await at(clock, COUNTDOWN_S + 1)
    assert not task.done() and prompter.shown_callbacks == []
    await at(clock, TIMEOUT_S)
    assert task.result() == Cancelled(CancelReason.TIMEOUT)


# --- constants and clocks ----------------------------------------------------------------------------------


async def test_countdown_constants_are_not_parameters() -> None:
    root = Path(hc.__file__).parent
    assert (COUNTDOWN_S, SHOW_LIMIT_S, JUMP_SLACK_S) == (3.0, 2.0, 1.0)
    for fn in (ConfirmQueue.__init__, TerminalPrompter.__init__, ConfirmQueue.submit, ConfirmQueue.confirm):
        assert not {"countdown", "countdown_s", "timeout_s", "show_limit"} & set(
            inspect.signature(fn).parameters
        )
    allowed = {"session/confirm.py", "session/confirm_types.py", "session/confirm_heads_up.py",
               "session/confirm_render.py",
               "app/prompter.py", "app/confirm_card.py"}  # F153: the pop-up reads the constants  # fmt: skip
    for path in root.rglob("*.py"):
        rel = path.relative_to(root).as_posix()
        if rel not in allowed:
            body = path.read_text()
            assert "COUNTDOWN_S" not in body and "SHOW_LIMIT_S" not in body, rel


async def test_clocks_have_monotonic() -> None:
    loop_clock = LoopClock()
    first = loop_clock.monotonic()
    await loop_clock.sleep(0.01)
    assert loop_clock.monotonic() >= first + 0.009
    fake = FakeAsyncClock()
    assert fake.monotonic() == 0.0
    fake.advance(1.5)
    assert fake.monotonic() == 1.5


async def test_a_cancelled_countdown_timer_never_goes_ahead() -> None:
    """Security review LOW: only a countdown that ran out (not one that was cancelled) may go ahead."""
    queue, prompter, clock = setup([HANG])
    task = asyncio.create_task(queue.submit(heads_up()))
    await at(clock, 1.0)
    active = queue._active
    assert active is not None and active.timer is not None
    active.timer.cancel()
    await settle()
    assert task.result() == OTHER and prompter.cancelled == 1
    await at(clock, 10.0)
    assert task.result() == OTHER
