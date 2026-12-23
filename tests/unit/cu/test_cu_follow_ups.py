"""task-stream (human 2026-12-24): speech from the same listening stretch joins the running vision task at
the next turn boundary as a user text block; the task doesn't end while some is queued; a correction is just
text."""

from typing import Any

import pytest

from hc.cu import finish
from hc.cu.prompt import SYSTEM
from hc.session.follow_ups import ADDED, FollowUps, carry, note
from unit.cu.cu_support import FakeCu, call, play, rig


class SaysMore(FakeCu):
    """Adds the user's follow-up while the given model call is in flight (between turns)."""

    def __init__(self, queue: FollowUps, at: dict[int, tuple[str, str]], *turns: Any) -> None:
        super().__init__(*turns)
        self.queue, self.at = queue, at

    async def step(self, history: Any, content: Any) -> Any:
        got = await super().step(history, content)
        said = self.at.get(len(self.sent))
        if said is not None:
            assert self.queue.add(*said)
        return got


def done(summary: str = "Opened it.") -> dict[str, Any]:
    return {"type": "tool_use", "id": "toolu_done_1", "name": "task_done", "input": {"summary": summary}}


@pytest.mark.asyncio
async def test_a_follow_up_is_appended_between_turns_as_user_text() -> None:
    queue = FollowUps()
    provider = SaysMore(queue, {1: ("tsk_follow0000000001", "then search for cats")},
                        (call("left_click", coordinate=[5, 5]),), "Searched.")  # fmt: skip
    run = await play(rig(provider), follow_ups=queue)
    assert run.code == 0 and len(provider.sent) == 2
    second = provider.sent[1]
    assert second.results and second.text == ADDED + "then search for cats"
    assert queue.joined == ["tsk_follow0000000001"] and not queue.pending


@pytest.mark.asyncio
async def test_the_task_does_not_end_while_a_follow_up_is_queued() -> None:
    queue = FollowUps()
    # the model says it's done in the same reply the user keeps talking through
    provider = SaysMore(queue, {1: ("tsk_follow0000000001", "and open a new tab")}, "Opened Safari.",
                        (call("key", text="cmd+t"),), "Opened a tab.")  # fmt: skip
    run = await play(rig(provider), follow_ups=queue)
    assert run.code == 0 and len(provider.sent) == 3
    assert provider.sent[1].text == ADDED + "and open a new tab" and provider.sent[1].results == ()
    # the follow-up's step went through the gate like any other
    assert [m.body.member for m in run.link.of("input")] == ["key"]
    assert queue.summary == "Opened a tab."


@pytest.mark.asyncio
async def test_a_trailing_task_done_is_not_honoured_while_a_follow_up_waits() -> None:
    queue = FollowUps()
    provider = SaysMore(queue, {1: ("tsk_follow0000000001", "no, Safari instead")},
                        (call("left_click", coordinate=[5, 5]), done()), "Switched to Safari.")  # fmt: skip
    run = await play(rig(provider), follow_ups=queue)
    assert len(provider.sent) == 2
    answers = provider.sent[1].results
    assert answers[-1].tool_id == "toolu_done_1" and answers[-1].text == finish.MORE
    assert provider.sent[1].text == ADDED + "no, Safari instead"  # a correction is just text for the model
    assert run.code == 0


@pytest.mark.asyncio
async def test_a_follow_up_queued_before_the_first_turn_joins_the_opening() -> None:
    queue = FollowUps()
    assert queue.add("tsk_follow0000000001", "and make it loud")
    provider = FakeCu("Playing.")
    await play(rig(provider), follow_ups=queue)
    opening = provider.sent[0].text or ""
    assert opening.startswith("Task: ") and opening.endswith(ADDED + "and make it loud")


@pytest.mark.asyncio
async def test_rehearsal_never_takes_follow_ups() -> None:
    queue = FollowUps()
    assert queue.add("tsk_follow0000000001", "and then delete it")
    provider = FakeCu("Planned.")
    await play(rig(provider, live=False), follow_ups=queue)
    assert queue.pending and queue.joined == [] and ADDED not in (provider.sent[0].text or "")


def test_follow_up_text_is_escaped_and_closed_queues_refuse() -> None:
    assert note(()) is None
    assert note(("a‮b",)) == ADDED + "a\\u202eb"  # bidi/format characters are escaped like shown text
    queue = FollowUps()
    queue.add("tsk_follow0000000001", "x")
    assert queue.close() == [("tsk_follow0000000001", "x")] and not queue.add("tsk_follow0000000002", "y")


def test_carry_keeps_the_words_first_and_bounds_the_context() -> None:
    got = carry(["search for it"], "open Safari", "Safari is open.")
    assert got == "search for it\n\nPrevious task: open Safari (it ended: Safari is open.)"
    long = carry(["x" * 1990], "y" * 900, None)
    assert long == "x" * 1990 and len(carry(["a"], "b" * 5000, None)) <= 2000


def test_the_prompt_says_later_messages_may_change_the_task() -> None:
    assert "Later user messages may add steps or change the task; follow the latest." in SYSTEM
