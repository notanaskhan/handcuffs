"""ADR 0081 item 7 (realtime § 4.4): a batch of deterministic actions that all ran ends the task with the
model's own sentence: no settle screenshot, no second model turn. Questions, follow-ups, a failure or any
non-deterministic step keep the look."""

from typing import Any

import pytest

from hc.cu import settled
from hc.safety.intent import TargetInfo
from hc.session.follow_ups import FollowUps
from unit.cu.cu_support import NO_SENDS, FakeCu, FakeReader, call, facts, play, rig
from unit.cu.test_cu_files import files, outcome

pytestmark = pytest.mark.asyncio


def extra(name: str, **data: Any) -> dict[str, Any]:
    return {"type": "tool_use", "id": f"toolu_{name}_1", "name": name, "input": data}


URL = extra("open_url", url="https://example.com/search?q=lofi")


class Says(FakeCu):
    """A reply with tool calls *and* a sentence."""

    def __init__(self, text: str, *turns: Any) -> None:
        super().__init__(*turns)
        self.text = text

    queue: FollowUps | None = None

    async def step(self, history: Any, content: Any) -> Any:
        got = await super().step(history, content)
        if self.queue is not None and len(self.sent) == 1:
            self.queue.add("tsk_follow0000000001", "and then search cats")
        if got.calls and len(self.sent) == 1:
            return type(got)(calls=got.calls, text=self.text, stop_reason=got.stop_reason, usage=got.usage,
                             model_ms=got.model_ms)  # fmt: skip
        return got


def _search_box() -> Any:
    return facts("AXTextField", "Search").model_copy(update={"subrole": "AXSearchField", "in_web": True})


@pytest.mark.parametrize("batch", [
    (call("type", text="lo-fi beats\n"),), (call("key", text="cmd+l"), call("type", text="lofi\n")),
    (URL, call("type", text="lofi\n")),
])  # fmt: skip
async def test_a_deterministic_batch_with_a_sentence_ends_in_one_turn(batch: tuple[Any, ...]) -> None:
    provider = Says("Opened it.", batch)
    run = await play(rig(provider, hits=[_search_box()] * 3), "open lo-fi music", asked=FakeReader(NO_SENDS))
    assert run.code == 0 and len(provider.sent) == 1, [r.text for r in provider.sent[-1].results]
    assert run.link.screens == 1  # the opening look only


@pytest.mark.parametrize(
    "batch", [(URL,), (extra("launch", app="Safari"),), (extra("media", action="play_pause"),)]
)
async def test_an_open_or_launch_with_narration_alone_still_gets_its_look(batch: tuple[Any, ...]) -> None:
    """Security pass MEDIUM: only task_done, or a batch with a search or a file step, ends without a look."""
    provider = Says("Opened it.", batch, "Done.")
    await play(rig(provider), "open lo-fi music")
    assert len(provider.sent) == 2


@pytest.mark.parametrize("task", ["what's the weather in Dubai", "how tall is the Burj Khalifa?",
                                  "check the price of gold"])  # fmt: skip
async def test_a_question_still_gets_its_look(task: str) -> None:
    provider = Says("Looking.", (call("type", text="weather\n"),), "It is 31 C.")
    asked = FakeReader({**NO_SENDS, "question": True})
    run = await play(rig(provider, hits=[_search_box()] * 2), task, asked=asked)
    assert len(provider.sent) == 2 and run.link.screens == 2


async def test_without_a_sentence_or_with_a_click_the_loop_goes_on() -> None:
    plain = FakeCu((URL,), "Done.")
    run = await play(rig(plain), "open example")
    assert len(plain.sent) == 2
    clicked = Says("Clicked.", (call("left_click", coordinate=[5, 5]),), "Done.")
    run = await play(rig(clicked), "open example")
    assert len(clicked.sent) == 2 and run.link.screens == 2


async def test_a_return_that_may_send_is_not_deterministic() -> None:
    box = facts("AXTextArea", "Message").model_copy(update={"in_web": False})
    provider = Says("Typed.", (call("type", text="hi\n"),), "ok")
    await play(rig(provider, hits=[box, box]), "message Sam hi")
    assert len(provider.sent) == 2


async def test_a_failed_step_or_a_queued_follow_up_keeps_the_loop() -> None:
    failed = Says("Searched.", (call("type", text="cats\n"),), "It failed.")
    await play(
        rig(failed, hits=[_search_box()] * 2, inputs=[("done", None), ("failed", "unsupported")]),
        "search cats",
    )
    assert len(failed.sent) == 2
    queue = FollowUps()
    more = Says("Searched.", (call("type", text="cats\n"),), "Searched.")
    more.queue = queue  # the user keeps talking while the model answers
    await play(rig(more, hits=[_search_box()] * 2), "search cats", follow_ups=queue)
    assert len(more.sent) == 2


async def test_a_file_listing_needs_its_answer_read_but_a_file_open_does_not() -> None:
    listed = Says("Listed.", (files(action="list", folder="~/Downloads"),), "Here they are.")
    await play(rig(listed, inputs=[("done", None, outcome(items=[]))]), "list my downloads")
    assert len(listed.sent) == 2


def test_the_kinds_read_structure_only() -> None:
    search = TargetInfo(role="AXTextField", subrole="AXSearchField", label="x", context="none", in_web=True,
                        window_default_button=False, secure=False)  # fmt: skip
    chat = TargetInfo(role="AXTextArea", label="Message", context="none", in_web=False, secure=False)
    assert settled.kind("key", "return", search, "com.apple.Safari") == settled.SEARCH
    assert settled.kind("key", "return", chat, "com.example.app") == settled.OTHER
    assert (
        settled.kind("key", "return", chat, "com.example.app", ("note:return.model_search",))
        == settled.SEARCH
    )
    assert settled.kind("open_url", None, None, "x.y") == settled.DET
    assert settled.kind("left_click", None, None, "x.y") == settled.OTHER
    assert settled.ends([settled.PREP, settled.SEARCH]) and settled.ends([settled.FILE])
    assert not settled.ends([settled.DET]) and settled.ends([settled.DET, settled.FILE])
    assert not settled.ends([settled.PREP]) and not settled.ends([settled.PREP, settled.DET])
    assert not settled.ends([]) and not settled.ends([settled.DET, settled.OTHER])
    assert settled.file_kind("list") == settled.OTHER and settled.file_kind("move") == settled.FILE


async def test_unread_words_count_as_a_question() -> None:
    """Fail closed: with no read of the user's words, the answer may be needed, so the look stays."""
    provider = Says("Searched.", (call("type", text="cats\n"),), "Done.")
    await play(rig(provider, hits=[_search_box()] * 2), "search cats")
    assert len(provider.sent) == 2
