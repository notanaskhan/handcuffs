"""Release 2 item 1: streamed plans. Each call starts as soon as it lands, through the same gate; the batch
rules hold as calls arrive (halt after a failure or a step that changed nothing, task_done only last)."""

import asyncio
from typing import Any

import pytest

from hc.cu.calls import HALT
from hc.cu.finish import NOT_LAST
from unit.cu.cu_support import FakeStreamCu, call, facts, play, rig

pytestmark = pytest.mark.asyncio


def done(summary: str = "Done.") -> dict[str, Any]:
    return {"type": "tool_use", "id": "toolu_done", "name": "task_done", "input": {"summary": summary}}


def ask_call() -> dict[str, Any]:
    return {"type": "tool_use", "id": "toolu_ask", "name": "ask_user",
            "input": {"question": "Which one?", "choices": ["A", "B"]}}  # fmt: skip


async def test_the_first_step_runs_while_the_model_is_still_writing_the_next() -> None:
    holder: dict[str, Any] = {}

    async def between(i: int) -> None:  # the model's second call waits until the first click has posted
        run = holder["run"]
        for _ in range(200):
            if len(run.link.of("input")) >= i:
                holder.setdefault("landed", []).append(i)
                return
            await asyncio.sleep(0.005)
        raise AssertionError("the first step never started before the stream went on")

    clicks = (call("left_click", coordinate=[10, 10]), call("left_click", 2, coordinate=[20, 20]))
    provider = FakeStreamCu(clicks, "Done.", between=between)
    run = rig(provider)
    holder["run"] = run
    await play(run)
    assert holder["landed"] == [1]
    assert [m.body.member for m in run.link.of("input")] == ["left_click", "left_click"]
    assert run.code == 0
    results = provider.sent[1].results
    assert [r.is_error for r in results] == [False, False]


async def test_the_first_streamed_reply_records_call_to_first_step(monkeypatch: pytest.MonkeyPatch) -> None:
    from hc.cu import loop

    seen: list[tuple[int, int]] = []
    original = loop.CuTask.finish

    def finish(self: Any, session: Any, io: Any, progress: Any) -> None:
        seen.append((self.stream_call_ms, self.stream_step_ms))
        original(self, session, io, progress)

    monkeypatch.setattr(loop.CuTask, "finish", finish)
    provider = FakeStreamCu((call("left_click", coordinate=[5, 5]),), "Done.")
    await play(rig(provider))
    assert seen and seen[0][0] == 3 and seen[0][1] >= 1


async def test_a_failed_step_halts_the_calls_that_land_after_it() -> None:
    provider = FakeStreamCu((call("left_click", coordinate=[5, 5]), call("type", text="hunter2"),
                             call("key", text="Return")), "stop")  # fmt: skip
    run = await play(rig(provider, hits=[facts("AXTextField", "Email"),
                                         facts("AXSecureTextField", "Password", secure=True)]))  # fmt: skip
    assert [m.body.member for m in run.link.of("input")] == ["left_click"]
    results = provider.sent[1].results
    assert results[1].is_error and "secure" in (results[1].text or "")
    assert results[2].is_error and results[2].text == HALT


async def test_a_step_that_changed_nothing_halts_the_rest_so_the_model_looks_first() -> None:
    provider = FakeStreamCu((call("left_click", coordinate=[5, 5]), call("left_click", 2, coordinate=[9, 9])),
                            "stop")  # fmt: skip
    run = await play(rig(provider, inputs=[("done", None, None, False)]))
    assert len(run.link.of("input")) == 1
    results = provider.sent[1].results
    assert not results[0].is_error and results[1].text == HALT


async def test_a_trailing_task_done_ends_the_task_after_the_streamed_steps() -> None:
    provider = FakeStreamCu((call("left_click", coordinate=[5, 5]), done("Clicked it.")))
    run = await play(rig(provider))
    assert len(provider.sent) == 1 and len(run.link.of("input")) == 1
    assert run.code == 0


async def test_a_task_done_before_more_calls_is_refused_and_the_rest_halts() -> None:
    provider = FakeStreamCu((done(), call("left_click", coordinate=[5, 5])), "stop")
    run = await play(rig(provider))
    assert run.link.of("input") == []
    results = provider.sent[1].results
    assert results[0].text == NOT_LAST and results[1].text == HALT


async def test_an_ask_alone_is_asked_and_nothing_runs() -> None:
    provider = FakeStreamCu((ask_call(),))
    run = await play(rig(provider))
    assert run.link.of("input") == [] and len(provider.sent) == 1
    assert any("Which one?" in line for line in run.out + run.err + run.printed)


async def test_an_ask_followed_by_a_step_is_refused_and_the_step_halts() -> None:
    provider = FakeStreamCu((ask_call(), call("left_click", coordinate=[5, 5])), "stop")
    run = await play(rig(provider))
    assert run.link.of("input") == []
    results = provider.sent[1].results
    assert results[0].is_error and results[1].text == HALT


async def test_a_cut_stream_keeps_what_ran_and_ends_the_task() -> None:
    provider = FakeStreamCu((call("left_click", coordinate=[5, 5]), call("left_click", 2, coordinate=[9, 9])),
                            fail_after=1)  # fmt: skip
    run = await play(rig(provider))
    assert len(run.link.of("input")) == 1
    assert run.code != 0 and any("didn't answer" in e for e in run.err)


async def test_a_refusal_stop_reason_ends_the_task_declined() -> None:
    provider = FakeStreamCu((call("screenshot"),), stop="refusal")
    run = await play(rig(provider))
    assert run.link.of("input") == []
    assert any("declined" in line for line in run.out + run.err + run.printed)


@pytest.mark.timing
async def test_a_stop_while_the_model_writes_ends_at_once() -> None:
    holder: dict[str, Any] = {}

    async def between(i: int) -> None:
        while not holder["run"].link.of("input"):
            await asyncio.sleep(0.005)
        holder["run"].session.stop_switch.stop("cli")
        await asyncio.sleep(5)  # the model is slow: the stop must not wait for it

    provider = FakeStreamCu((call("left_click", coordinate=[5, 5]), call("left_click", 2, coordinate=[9, 9])),
                            between=between)  # fmt: skip
    run = rig(provider)
    holder["run"] = run
    began = asyncio.get_running_loop().time()
    await play(run)
    assert asyncio.get_running_loop().time() - began < 2
    assert len(run.link.of("input")) == 1
