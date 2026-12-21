"""F043: ConfirmQueue answers, timeout and FIFO order (docs/sprints/F043.md), with a scripted Prompter."""

import asyncio

import pytest

from hc.session.confirm import (
    TIMEOUT_S,
    Approved,
    Cancelled,
    CancelReason,
    ConfirmQueue,
    ConfirmResult,
    NoAnswer,
    TurnOutcome,
)
from unit.session.support import HANG, FakeAsyncClock, ScriptedPrompter, request, settle

pytestmark = pytest.mark.asyncio


async def ask_once(answer: object) -> tuple[ConfirmResult, ScriptedPrompter]:
    prompter = ScriptedPrompter([answer])
    queue = ConfirmQueue(prompter, clock=FakeAsyncClock())
    return await asyncio.wait_for(queue.submit(request(7)), 2), prompter


async def test_y_approves_with_the_same_action_and_decision() -> None:
    result, prompter = await asyncio.wait_for(ask_once(b"y\n"), 2)
    assert result == Approved(action_id="act_7", decision_id="dec_7")
    assert result.turn_outcome is TurnOutcome.PROCEED
    assert len(prompter.shown) == 1


async def test_n_declines_and_tells_the_planner_only_a_fixed_string() -> None:
    result, _ = await asyncio.wait_for(ask_once(b"n\n"), 2)
    assert result == Cancelled(CancelReason.DECLINED)
    assert result.turn_outcome is TurnOutcome.DECLINED
    assert result.planner_feedback() == "user declined"


@pytest.mark.parametrize("line", [b"y\n", b"Y\n"])
async def test_only_exact_y_approves(line: bytes) -> None:
    result, _ = await asyncio.wait_for(ask_once(line), 2)
    assert isinstance(result, Approved)


@pytest.mark.parametrize("line", [b"y", b"Y"])
async def test_y_without_newline_is_other_input(line: bytes) -> None:
    """F183 (F138 security review (a)): moved from the approve set; only the exact line `y⏎`/`Y⏎` approves."""
    result, _ = await asyncio.wait_for(ask_once(line), 2)
    assert result == Cancelled(CancelReason.OTHER_INPUT)


@pytest.mark.parametrize(
    "answer",
    [b"yes\n", b" y\n", b"y \n", b"y y\n", b"\n", b"", b"y\r\n", b"y\r", b"y\n\n", b"Y\nY\n", b"\xff\n",
     "y".encode("utf-16"), b"\xef\xbd\x99\n", NoAnswer.EOF, NoAnswer.TOO_LONG],
)  # fmt: skip
async def test_anything_else_cancels(answer: object) -> None:
    result, _ = await asyncio.wait_for(ask_once(answer), 2)
    assert result == Cancelled(CancelReason.OTHER_INPUT)
    assert result.turn_outcome is TurnOutcome.DECLINED
    assert result.planner_feedback() == "user declined"


async def test_no_terminal_cancels_as_other() -> None:
    result, _ = await asyncio.wait_for(ask_once(NoAnswer.UNAVAILABLE), 2)
    assert result == Cancelled(CancelReason.OTHER)


async def test_timeout_after_30_s_cancels_and_cancels_the_reader() -> None:
    assert TIMEOUT_S == 30
    clock = FakeAsyncClock()
    prompter = ScriptedPrompter([HANG])
    queue = ConfirmQueue(prompter, clock=clock)
    task = asyncio.create_task(queue.submit(request()))
    await settle()
    clock.advance(TIMEOUT_S - 0.001)
    await settle()
    assert not task.done()
    clock.advance(0.001)
    result = await asyncio.wait_for(task, 2)
    assert result == Cancelled(CancelReason.TIMEOUT)
    assert result.planner_feedback() == "confirmation timed out"
    assert prompter.cancelled == 1 and prompter.active == 0
    assert clock.sleepers == 0
    assert any("timed out" in n for n in prompter.notices)
    await settle()
    assert queue.idle


async def test_prompter_error_fails_closed() -> None:
    class Broken(ScriptedPrompter):
        async def ask(self, show: object, request: object = None) -> bytes:
            raise RuntimeError("boom")

    queue = ConfirmQueue(Broken([]), clock=FakeAsyncClock())
    assert await asyncio.wait_for(queue.submit(request()), 2) == Cancelled(CancelReason.OTHER)


async def test_a_prompter_that_breaks_outside_ask_fails_closed_and_the_queue_goes_on() -> None:
    class SyncAsk(ScriptedPrompter):
        def ask(self, show: object, request: object = None) -> bytes:  # type: ignore[override]
            raise RuntimeError("not even a coroutine")

    class BadNotice(ScriptedPrompter):
        def notice(self, line: str) -> None:
            raise RuntimeError("cannot write")

    queue = ConfirmQueue(SyncAsk([]), clock=FakeAsyncClock())
    assert await asyncio.wait_for(queue.submit(request(1)), 2) == Cancelled(CancelReason.OTHER)
    assert await asyncio.wait_for(queue.submit(request(2, turn="trn_2")), 2) == Cancelled(CancelReason.OTHER)
    queue = ConfirmQueue(BadNotice([b"x\n"]), clock=FakeAsyncClock())
    assert await asyncio.wait_for(queue.submit(request(1, text="x" * (64 * 1024 + 1))), 2) == Cancelled(
        CancelReason.OTHER
    )


async def test_two_agents_are_prompted_in_submit_order_one_at_a_time() -> None:
    loop = asyncio.get_running_loop()
    first: asyncio.Future[bytes] = loop.create_future()
    second: asyncio.Future[bytes] = loop.create_future()
    prompter = ScriptedPrompter([first, second])
    queue = ConfirmQueue(prompter, clock=FakeAsyncClock())
    a = asyncio.create_task(queue.submit(request(1, agent="Ada", agent_id="agt_ada")))
    b = asyncio.create_task(queue.submit(request(2, agent="Bob", agent_id="agt_bob")))
    await settle()
    assert len(prompter.shown) == 1 and "Ada" in prompter.shown[0]
    first.set_result(b"y\n")
    assert await asyncio.wait_for(a, 2) == Approved(action_id="act_1", decision_id="dec_1")
    await settle()
    assert len(prompter.shown) == 2 and "Bob" in prompter.shown[1]
    second.set_result(b"y\n")
    assert await asyncio.wait_for(b, 2) == Approved(action_id="act_2", decision_id="dec_2")


async def test_too_large_text_is_never_truncated_but_cancelled() -> None:
    prompter = ScriptedPrompter([b"y\n"])
    queue = ConfirmQueue(prompter, clock=FakeAsyncClock())
    result = await asyncio.wait_for(queue.submit(request(text="x" * (64 * 1024 + 1))), 2)
    assert result == Cancelled(CancelReason.OTHER)
    assert prompter.shown == []
    assert any("too large to review" in n for n in prompter.notices)


async def test_text_up_to_64_kib_is_shown_in_full() -> None:
    text = "ab\n" * (64 * 1024 // 3) + "z"
    prompter = ScriptedPrompter([b"y\n"])
    queue = ConfirmQueue(prompter, clock=FakeAsyncClock())
    assert isinstance(await asyncio.wait_for(queue.submit(request(text=text)), 2), Approved)
    assert prompter.shown[0].count("│ ab") == 64 * 1024 // 3
    assert "│ z\n" in prompter.shown[0]


async def test_submit_rejects_anything_but_a_request() -> None:
    queue = ConfirmQueue(ScriptedPrompter([]), clock=FakeAsyncClock())
    with pytest.raises(TypeError):
        await asyncio.wait_for(queue.submit("act_1"), 2)  # type: ignore[arg-type]
