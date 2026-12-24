"""vision-speed (ADR 0077): a trailing `task_done` ends the task without the extra model turn and settle look,
only when every earlier call ran; and the timing fields `cu_end` carries."""

from types import SimpleNamespace
from typing import Any

import pytest

from hc.cu import finish
from hc.cu.loop import CuTask
from unit.cu.cu_support import FakeCu, call, play, rig


def done(summary: str = "Opened it.", n: int = 1) -> dict[str, Any]:
    return {"type": "tool_use", "id": f"toolu_done_{n}", "name": "task_done", "input": {"summary": summary}}


def url(n: int = 1) -> dict[str, Any]:
    return {"type": "tool_use", "id": f"toolu_url_{n}", "name": "open_url",
            "input": {"url": "https://www.youtube.com/results?search_query=lofi"}}  # fmt: skip


@pytest.mark.asyncio
async def test_a_trailing_task_done_ends_after_one_model_turn_and_no_settle_look() -> None:
    provider = FakeCu((call("left_click", coordinate=[5, 5]), done()))
    run = await play(rig(provider))
    assert run.code == 0
    assert len(provider.sent) == 1  # no second model call just to say done
    assert run.link.screens == 1  # the opening look only: no settle screenshot
    assert [m.body.member for m in run.link.of("input")] == ["left_click"]


@pytest.mark.asyncio
async def test_task_done_alone_is_done_with_its_summary() -> None:
    provider = FakeCu((done("Nothing to do."),))
    run = await play(rig(provider))
    assert run.code == 0 and len(provider.sent) == 1 and run.link.of("input") == []


@pytest.mark.asyncio
async def test_task_done_after_a_failed_action_is_refused_and_the_loop_goes_on() -> None:
    provider = FakeCu((call("left_click", coordinate=[5, 5]), done()), "Couldn't, stopped.")
    await play(rig(provider, inputs=[("refused", "stale")]))
    assert len(provider.sent) == 2  # the model sees the results
    answers = provider.sent[1].results
    assert answers[-1].tool_id == "toolu_done_1" and answers[-1].is_error
    assert answers[-1].text == finish.NOT_DONE and answers[-1].toolset is None


@pytest.mark.asyncio
async def test_task_done_before_other_calls_halts_the_batch() -> None:
    provider = FakeCu((done(), call("left_click", coordinate=[5, 5])), "ok")
    run = await play(rig(provider))
    assert run.link.of("input") == []  # nothing after the misplaced task_done ran
    first, second = provider.sent[1].results
    assert first.text == finish.NOT_LAST and first.is_error and second.is_error


@pytest.mark.asyncio
async def test_rehearsal_never_honours_task_done() -> None:
    provider = FakeCu((call("left_click", coordinate=[5, 5]), done()))
    run = await play(rig(provider, live=False))
    assert run.link.of("input") == [] and len(provider.sent) == 1


@pytest.mark.asyncio
async def test_without_task_done_the_old_two_turns_and_settle_look_hold() -> None:
    provider = FakeCu((call("left_click", coordinate=[5, 5]),), "Done.")
    run = await play(rig(provider))
    assert len(provider.sent) == 2 and run.link.screens == 2


def test_the_summary_is_bounded_and_falls_back_to_the_reply_text() -> None:
    assert len(finish.summary(done("x" * 500), "") or "") == finish.SUMMARY_MAX
    assert finish.summary(done("  "), " Opened. ") == "Opened."
    assert finish.summary({"name": "task_done", "input": None}, "") is None
    assert finish.split((done(),)) == ((), done())
    assert finish.split((url(), done()))[1] is not None
    custom = {**done(), "toolset_name": "computer"}  # a toolset member named task_done is not ours
    assert finish.split((custom,))[1] is None


class Diag:
    def __init__(self) -> None:
        self.rows: list[dict[str, int]] = []
        self.roles: list[str | None] = []

    def cu_end(self, *, agent: Any, run: str, counts: dict[str, int], role: str | None = None) -> None:
        self.rows.append(counts)
        self.roles.append(role)

    def cu_step(self, **_: Any) -> None:
        return None


@pytest.mark.asyncio
async def test_cu_end_carries_the_new_timing_fields() -> None:
    provider = FakeCu((call("left_click", coordinate=[5, 5]),), "Done.")
    run = rig(provider)
    task = CuTask(provider)
    task.state.screen_ms, task.state.screens, task.state.gate_ms, task.settle_ms = 30, 2, 4, 12
    diag = Diag()
    task.spend.add(provider_usage(), 5)
    progress = SimpleNamespace(diag=diag, run="0123456789abcdef")
    task.finish(run.session, SimpleNamespace(out=lambda _: None), progress)
    row = diag.rows[0]
    assert {k: row[k] for k in ("screen_ms", "screens", "settle_ms", "gate_ms", "done_early")} == {
        "screen_ms": 30, "screens": 2, "settle_ms": 12, "gate_ms": 4, "done_early": 0,
    }  # fmt: skip
    assert all(isinstance(v, int) for v in row.values())


def provider_usage() -> Any:
    from hc.providers.computer_use import CuUsage

    return CuUsage(input_tokens=10, output_tokens=5)
