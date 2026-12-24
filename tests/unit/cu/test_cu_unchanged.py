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


# Security pass MEDIUM (ADR 0082): a send, spend or delete that changed nothing is never retried.


class _Decision:
    def __init__(self, rule_ids: tuple[str, ...] = (), reasons: tuple[str, ...] = ()) -> None:
        self.rule_ids, self.reasons = rule_ids, reasons


class _State:
    unchanged: str | None = None


@pytest.mark.parametrize(
    "decision",
    [
        _Decision(("always_confirm.send",)),
        _Decision((), ("note:always_confirm.send_asked",)),
        _Decision(("always_confirm.spend",)),
        _Decision(("name_floor.delete",)),
        _Decision(("name_floor.submit",)),
    ],
)
def test_an_effectful_step_that_changed_nothing_halts_with_the_unsure_answer(decision: Any) -> None:
    state = _State()
    assert unchanged.after(state, "left_click", decision, False) == unchanged.UNSURE
    assert state.unchanged == "left_click"
    assert unchanged.after(state, "left_click", decision, True) is None and state.unchanged is None
    assert unchanged.after(state, "left_click", decision, None) is None


def test_a_plain_step_that_changed_nothing_does_not_halt() -> None:
    assert unchanged.after(_State(), "scroll", _Decision(("allow.default",)), False) is None
    assert unchanged.after(_State(), "scroll", None, False) is None


@pytest.mark.asyncio
async def test_the_loop_stops_without_retrying_an_unconfirmed_send(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(unchanged, "effectful", lambda decision: True)
    retry = call("left_click", 2, coordinate=[5, 5])
    provider = FakeCu((call("left_click", coordinate=[5, 5]), retry, done()), (retry, done(n=2)))
    run = await play(rig(provider, inputs=[("done", None, None, False), ("done", None, None, True)]))
    assert len(run.link.of("input")) == 1  # the second click in the batch, and any later retry, never ran
    assert len(provider.sent) == 1  # no model turn after it
    assert any(unchanged.UNSURE in line for line in run.out + run.printed)
