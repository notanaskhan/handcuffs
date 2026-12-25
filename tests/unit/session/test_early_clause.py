"""Release 2 item 2: the opening clause of a longer request runs on the stable partial, while the user is
still talking; the rest runs on the final. Replayed from a recorded transcript (partials as they came)."""

import asyncio
import time
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.cu import early_act, early_clause, reflex_target
from hc.cu.calls import State
from hc.cu.prewarm import key
from hc.engine import opening
from hc.providers.computer_use import CuResult
from hc.session.early_plan import EarlyPlan
from unit.cu.cu_support import FakeCu, play, rig
from unit.cu.test_cu_reflex import outcome, page

pytestmark = pytest.mark.timing
SAID = "open YouTube and search for lo-fi and play the first one"
# A recorded partial stream for SAID (on-device recognizer, ~180 ms apart); the user stops after the last.
PARTIALS = ("open", "open you", "open YouTube", "open YouTube and", "open YouTube and search",
            "open YouTube and search for", "open YouTube and search for lo",
            "open YouTube and search for lo-fi",
            "open YouTube and search for lo-fi and", "open YouTube and search for lo-fi and play",
            "open YouTube and search for lo-fi and play the first", SAID)  # fmt: skip
OPEN_URL = {"type": "tool_use", "id": "toolu_open_1", "name": "open_url",
            "input": {"url": "https://www.youtube.com/"}}  # fmt: skip


class Route:
    acting, decisions = "vision", None

    def __init__(self, cu: Any) -> None:
        self.cu = cu


def rigged(*turns: Any, allow: frozenset[str] = frozenset({"launch", "open_url"}),
           settle_s: float = 0.05) -> tuple[EarlyPlan, list[tuple[float, Any]], Any]:  # fmt: skip
    """The early plan on real timers; `act` posts a batch whose first step's tool is in `allow`."""
    provider = FakeCu(*turns)
    run = rig(provider)
    acted: list[tuple[float, Any]] = []
    plan = EarlyPlan(FakeClock(), lambda: False, settle_s=settle_s)

    async def act(state: Any, client: Any, batch: Any, cancel: Any, decisions: Any) -> Any:
        acted.append((time.monotonic(), batch))
        if batch[0]["name"] not in allow:
            return None  # the gate refused it (an app that isn't installed): nothing posted
        state.steps += 1
        done = tuple(CuResult(str(c["id"]), None, text="done") for c in batch)
        return early_act.EarlyRan(results=done, posted=1, first_at=time.monotonic())

    plan.bind(run.link.send, run.link.inbox, act=act)
    plan._route = Route(provider)
    return plan, acted, provider


async def speak(plan: EarlyPlan, partials: tuple[str, ...], gap_s: float = 0.03) -> float:
    for text in partials:
        plan.heard(False, text)
        await asyncio.sleep(gap_s)
    return time.monotonic()  # end of speech


@pytest.mark.asyncio
async def test_the_opening_runs_while_the_user_is_still_talking() -> None:
    plan, acted, provider = rigged()
    began = time.monotonic()
    ended = await speak(plan, PARTIALS)
    assert len(acted) == 1, "one early start, kept while the partial grew"
    at, batch = acted[0]
    assert [(c["name"], c["input"]) for c in batch] == [("launch", {"app": "YouTube"})]
    assert at < ended - 0.1, "the opening ran well before the end of speech"
    assert provider.sent == [], "no model call: the step was built from the words"
    assert at - began < 0.5
    assert await plan.prewarm.claim(SAID) is None  # never the task's first turn
    note = plan.prewarm.take_note()
    assert note is not None and "launch" in note.note() and note.partial_ms() >= 1
    assert plan.prewarm.take_note() is None


@pytest.mark.asyncio
async def test_a_name_the_gate_refuses_goes_to_the_planner_as_the_clause_alone() -> None:
    plan, acted, provider = rigged((OPEN_URL,), allow=frozenset({"open_url"}))
    await speak(plan, PARTIALS, gap_s=0.04)
    for _ in range(50):
        if len(acted) >= 2:
            break
        await asyncio.sleep(0.01)
    assert [b[0]["name"] for _, b in acted] == ["launch", "open_url"]
    assert provider.sent[0].text is not None and provider.sent[0].text.startswith("Task: open YouTube\n")
    await plan.prewarm.claim(SAID)
    note = plan.prewarm.take_note()
    assert note is not None and "open_url" in note.note()


@pytest.mark.asyncio
async def test_a_host_opens_its_front_page_only() -> None:
    plan, acted, _ = rigged()
    await speak(plan, ("go to github dot com and", "go to github dot com and sign in", "go to github dot com "
                       "and sign in with my account"))  # fmt: skip
    assert acted and acted[0][1][0]["name"] == "open_url"
    assert acted[0][1][0]["input"]["url"].endswith("://github.com/")


@pytest.mark.parametrize("partials", [
    ("open YouTube",),  # two words: never acts early (security pass HIGH)
    ("open YouTube and", "open YouTube and no", "open YouTube and no wait"),  # a hold word stops it
    ("click Continue and", "click Continue and then the first one"),  # a press waits for the final
    ("open the first one and", "open the first one and play it"),  # a position on the page
])  # fmt: skip
@pytest.mark.asyncio
async def test_nothing_runs_early_for(partials: tuple[str, ...]) -> None:
    plan, acted, _ = rigged()
    await speak(plan, partials, gap_s=0.08)
    await asyncio.sleep(0.1)
    assert acted == []


@pytest.mark.asyncio
async def test_atlas_speaking_blocks_the_clause() -> None:
    plan, acted, _ = rigged()
    plan.spoke(True)
    await speak(plan, PARTIALS)
    assert acted == []


@pytest.mark.asyncio
async def test_other_words_drop_the_clause_opening() -> None:
    plan, acted, _ = rigged(settle_s=0.2)
    await speak(plan, PARTIALS[:5], gap_s=0.02)
    assert plan.prewarm._slot is None and acted == []  # not settled yet
    plan.heard(False, "open Spotify and play jazz")
    assert plan._clause == key("open Spotify")


def test_lead_reads_only_the_opening_clause() -> None:
    got = opening.lead("Hey Housefly, please open YouTube and search for lo-fi")
    assert got is not None and (got.name, got.closed, got.rest) == ("YouTube", True, "search for lo-fi")
    assert opening.lead("open youtube.com/watch?v=1") is None  # a path, never a front page
    assert opening.lead("open it and play") is None
    assert opening.lead("type hello and press return") is None
    got = opening.lead("switch to Notes, then type hello")
    assert got is not None and got.name == "Notes" and got.rest == "type hello"
    assert early_clause.rest(SAID) == "search for lo-fi and play the first one"


@pytest.mark.asyncio
async def test_the_final_task_adopts_the_early_step_and_the_planner_is_told() -> None:
    class Claimed:
        async def claim(self, text: str) -> None:
            return None

        def take_note(self) -> early_clause.Early:
            ran = early_act.EarlyRan(results=(CuResult("early_open_1", None, text="done"),), posted=1,
                                     first_at=time.monotonic() - 0.4)  # fmt: skip
            batch = early_clause.quick_batch("YouTube", None)
            assert batch is not None
            st = State()
            st.steps = 1
            return early_clause.Early("open YouTube", st, ran, batch, stable_at=time.monotonic() - 0.9)

    provider = FakeCu("Searching.")
    run = rig(provider)
    await play(run, SAID, prewarm=Claimed())
    first = provider.sent[0].text or ""
    assert "already ran" in first and 'launch {"app": "YouTube"}: done' in first


@pytest.mark.asyncio
async def test_the_rest_runs_as_a_reflex_when_it_is_a_simple_press() -> None:
    reflex_target._memory.clear()

    class Claimed:
        async def claim(self, text: str) -> None:
            return None

        def take_note(self) -> early_clause.Early:
            ran = early_act.EarlyRan(results=(CuResult("early_open_1", None, text="done"),), posted=1,
                                     first_at=time.monotonic())  # fmt: skip
            batch = early_clause.quick_batch("the shop", None)
            assert batch is not None
            return early_clause.Early("open the shop", State(), ran, batch, stable_at=time.monotonic())

    provider = FakeCu()
    run = rig(provider, inputs=[("done", None, outcome())])
    b = page()
    run.link.map_elements, run.link.map_groups, run.link.map_texts = b.elements, b.groups, b.texts
    await play(run, "open the shop and click Continue", prewarm=Claimed())
    assert provider.sent == []  # no planner call: the rest was a simple press
    assert [m.body.args.map.judged.label for m in run.link.of("input")] == ["Continue"]
