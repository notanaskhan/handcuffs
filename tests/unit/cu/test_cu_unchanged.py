"""ADR 0082: when the last posted step changed nothing (the client's `input_result.changed` is false),
the loop never ends the task as done: the model is told, and an answer that still ends there says so
plainly. Three step kinds stand for any app: a click, a key and a scroll."""

from typing import Any

import pytest

from hc.cu import finish, unchanged
from unit.cu.cu_support import FakeCu, call, play, rig


def done(summary: str = "Sent it.", n: int = 1) -> dict[str, Any]:
    return {"type": "tool_use", "id": f"toolu_done_{n}", "name": "task_done", "input": {"summary": summary}}


STEPS = [
    call("left_click", coordinate=[5, 5]),
    call("key", text="Down"),
    call("scroll", coordinate=[5, 5], scroll_direction="down", scroll_amount=2),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("step", STEPS, ids=lambda s: s["name"])
async def test_a_trailing_task_done_after_an_unchanged_step_is_refused_and_the_model_is_told(
    step: Any,
) -> None:
    provider = FakeCu((step, done()), "Still nothing.")
    run = await play(rig(provider, inputs=[("done", None, None, False)]))
    assert len(provider.sent) == 2  # the settle look and the refusal went back to the model
    answers = provider.sent[1].results
    assert answers[-1].tool_id == "toolu_done_1" and answers[-1].is_error
    assert answers[-1].text == unchanged.NOT_ENDED
    assert any(unchanged.NOTE in (r.text or "") for r in answers)
    # it still ends right there: the answer says what was done and that nothing changed
    member = step["name"]
    assert any(unchanged.answer(member) in line for line in run.out + run.printed)
    assert not any("Still nothing." in line for line in run.out)


@pytest.mark.asyncio
async def test_a_changed_or_unknown_step_still_ends_at_once() -> None:
    for changed in (True, None):
        provider = FakeCu((call("left_click", coordinate=[5, 5]), done()))
        run = await play(rig(provider, inputs=[("done", None, None, changed)]))
        assert run.code == 0 and len(provider.sent) == 1, changed


@pytest.mark.asyncio
async def test_a_later_step_that_changed_something_clears_it() -> None:
    provider = FakeCu(
        (call("left_click", coordinate=[5, 5]),), (call("left_click", coordinate=[9, 9]), done())
    )
    run = await play(rig(provider, inputs=[("done", None, None, False), ("done", None, None, True)]))
    assert run.code == 0 and len(provider.sent) == 2
    assert unchanged.NOTE in (provider.sent[1].results[-1].text or "")
    assert not any("nothing changed" in line for line in run.out + run.printed)


def test_the_answer_names_the_step() -> None:
    assert unchanged.answer("left_click") == "I clicked but nothing changed."
    assert unchanged.answer("key") == "I pressed the key but nothing changed."
    assert unchanged.answer("other") == "I did that but nothing changed."
    assert finish.NOT_DONE != unchanged.NOT_ENDED
