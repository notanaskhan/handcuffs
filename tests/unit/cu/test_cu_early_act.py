"""ADR 0086 (docs/general-agent.md § 6): act on partial speech. While the user is still speaking, an early
reply made only of opening steps (open an app, a tab or a page, a Space, full screen) runs at once, every step
through the gate; the task that claims it never runs them twice. Anything else waits for the final words; a
different final starts fresh from a new screenshot (what was opened stays)."""

import asyncio
import contextlib
from dataclasses import replace
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.cu import early_act, early_gate
from hc.cu.calls import State
from hc.cu.client import CuClient
from hc.cu.prewarm import Prewarm
from hc.session.session import Session
from unit.cu.cu_support import SAFARI, SENDS_ON, CuRun, FakeCu, call, play, rig

pytestmark = pytest.mark.asyncio


def extra(name: str, n: int = 1, **data: Any) -> dict[str, Any]:
    return {"type": "tool_use", "id": f"toolu_{name}_{n}", "name": name, "input": data}


LAUNCH = extra("launch", app="Safari")
URL = extra("open_url", url="https://www.youtube.com/")


def client(run: CuRun) -> CuClient:
    return CuClient(run.link.send, run.link.inbox.cu, str(run.session.agent.id), FakeClock(), lambda: False)


def actor(run: CuRun) -> Any:
    """The tree's actor on the rig: a second (early) session on the same link, keys and stop switch."""
    made: list[Session] = []

    async def act(state: State, cu: Any, batch: tuple[dict[str, Any], ...], cancel: Any = None) -> Any:
        session = Session(target=SAFARI, self_bundle_ids=frozenset(), emit=lambda _: None,
                          tickets=run.keys.issuer(), clock=FakeClock(), ui_language="en",
                          stop=run.session.stop_switch, live=lambda: True, acts=run.link.sender)  # fmt: skip
        session.ctx = replace(session.ctx, labels=SENDS_ON)
        made.append(session)
        return await early_act.run(session, run.link.inbox, cu, state, batch, cancel)

    act.made = made  # type: ignore[attr-defined]
    return act


def inputs(run: CuRun) -> list[str]:
    return [m.body.member for m in run.link.of("input")]


async def early(run: CuRun, text: str) -> Prewarm:
    prewarm = Prewarm()
    assert prewarm.begin(text, run.provider, client(run), act=actor(run))
    for _ in range(50):
        await asyncio.sleep(0.01)
        if prewarm._slot is not None and prewarm._slot[1].done():
            break
    return prewarm


async def test_an_opening_step_runs_while_the_user_speaks_and_the_task_never_repeats_it() -> None:
    provider = FakeCu((LAUNCH,), "Done.")
    run = rig(provider)
    prewarm = await early(run, "open safari and")
    assert inputs(run) == ["launch"]  # before the final words
    await play(run, "open Safari and", prewarm=prewarm)
    assert inputs(run) == ["launch"] and prewarm.hits == 1 and run.code == 0
    assert len(provider.sent) == 2 and provider.sent[1].results[0].text.startswith("done")


@pytest.mark.parametrize("reply", [
    (call("left_click", coordinate=[5, 5]),), (call("type", text="lofi"),), (call("key", text="Return"),),
    (LAUNCH, call("type", text="hello")), (extra("paste", text="x"),), (extra("spotlight", query="x"),),
    (extra("media", action="play_pause"),), (extra("window", action="minimize"),),
    (extra("files", action="trash", paths=["~/a"]),),
])  # fmt: skip
async def test_anything_but_opening_steps_waits_for_the_final_words(reply: tuple[Any, ...]) -> None:
    provider = FakeCu(reply, "Done.")
    run = rig(provider)
    await early(run, "do the thing")
    assert inputs(run) == []


async def test_a_different_final_starts_fresh_and_what_was_opened_stays() -> None:
    provider = FakeCu((URL,), "Done.")
    run = rig(provider)
    prewarm = await early(run, "open youtube and play lo-fi")
    assert inputs(run) == ["open_url"]
    await play(run, "open youtube and play jazz", prewarm=prewarm)
    assert prewarm.misses == 1 and inputs(run) == ["open_url"]
    assert (provider.sent[-1].text or "").startswith("Task: open youtube and play jazz")
    assert provider.sent[-1].image is not None  # a fresh screenshot


async def test_the_gate_still_judges_each_early_step() -> None:
    """A launch the gate denies (a protected app) posts nothing early; the task then meets the same deny."""
    provider = FakeCu((extra("launch", app="System Settings"),), "I can't open that.")
    run = rig(provider)
    prewarm = await early(run, "open system settings")
    assert inputs(run) == []
    early_open = prewarm._slot[1].result()  # type: ignore[union-attr]
    assert early_open is not None and early_open.ran is None  # nothing posted: the task runs it itself
    await play(run, "open system settings", prewarm=prewarm)
    assert inputs(run) == [] and "Not allowed" in (provider.sent[1].results[0].text or "")


async def test_only_a_plain_allow_is_posted_early() -> None:
    class Held:
        event, decision = "held", None

    runner = early_act.EarlyRunner.__new__(early_act.EarlyRunner)
    assert await runner._card(None, Held()) == early_act.NOT_EARLY  # type: ignore[arg-type]


def test_the_opening_gate() -> None:
    done = {"type": "tool_use", "id": "t", "name": "task_done", "input": {"summary": "ok"}}
    assert early_gate.opening_batch((LAUNCH, URL)) == (LAUNCH, URL)
    assert early_gate.opening_batch((LAUNCH, done)) == (LAUNCH,)
    assert early_gate.opening_batch((extra("window", action="full_screen"), extra("space_left"))) is not None
    for bad in [(), (done,), (LAUNCH,) * 4, ({**LAUNCH, "toolset_name": "computer"},),
                (extra("window", action="tile_left"),), (extra("window"),), ("junk",)]:  # fmt: skip
        assert early_gate.opening_batch(bad) is None  # type: ignore[arg-type]


def test_early_ms_is_how_long_before_the_task_the_first_action_landed() -> None:
    task, ran_state = State(), State()
    ran_state.steps = 1
    ran = early_act.EarlyRan(results=(), posted=1, first_at=task.started - 0.4)
    assert (
        390 <= early_act.adopt(task, ran_state, ran) <= 410 and task.first_action_ms == 0 and task.steps == 1
    )
    later = State()
    assert (
        early_act.adopt(later, ran_state, early_act.EarlyRan((), posted=1, first_at=later.started + 0.2)) == 0
    )
    assert later.first_action_ms is not None and 190 <= later.first_action_ms <= 210


@pytest.mark.parametrize("live,busy,stopped,bundle", [
    (False, False, False, "com.apple.Safari"), (True, True, False, "com.apple.Safari"),
    (True, False, True, "com.apple.Safari"), (True, False, False, None),
])  # fmt: skip
async def test_the_tree_acts_early_only_live_idle_and_with_a_front_app(
    live: bool, busy: bool, stopped: bool, bundle: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from hc.session import early_session

    built: list[Any] = []
    tree = SimpleNamespace(live=lambda: live, tasks=SimpleNamespace(busy=busy, task_seq=3),
                           switch=SimpleNamespace(stopped=stopped))  # fmt: skip
    ctx = SimpleNamespace(bundle_id=bundle, app="Safari")
    state = SimpleNamespace(shot=SimpleNamespace(result=SimpleNamespace(body=SimpleNamespace(context=ctx))))
    monkeypatch.setattr(early_session, "build_session", lambda **kw: built.append(kw))
    act = early_session.actor(tree, None, None, frozenset(), None)
    assert await act(state, None, (LAUNCH,), early_act.Cancel()) is None and built == []


async def test_a_drop_while_acting_lets_the_step_finish_and_the_next_claim_waits_for_it() -> None:
    gate = asyncio.Event()
    provider = FakeCu((LAUNCH,), "Done.")
    run = rig(provider)

    async def slow(state: State, cu: Any, batch: Any, cancel: Any) -> Any:
        await gate.wait()
        return None

    prewarm = Prewarm()
    prewarm.begin("open safari", provider, client(run), act=slow)
    await asyncio.sleep(0.02)
    task = prewarm._slot[1]  # type: ignore[index]
    phase = prewarm._phase
    prewarm.drop()  # the user kept talking with other words
    await asyncio.sleep(0)
    assert not task.cancelled() and not task.done()
    assert phase.cancelled and prewarm._settling == [task]  # M5: cancelled (no further step), then awaited
    claim = asyncio.ensure_future(prewarm.claim("something else"))
    await asyncio.sleep(0.02)
    assert not claim.done()  # waits for the opening step to land before a fresh start
    gate.set()
    assert await claim is None and task.done() and not task.cancelled()


@pytest.mark.parametrize("url", [
    "https://www.youtube.com/results?search_query=lofi", "https://example.com/#x", "https://example.com/a/b",
    "https://example.com/?", "https://example.com/search", 42,
])  # fmt: skip
def test_early_open_url_is_a_front_page_only(url: Any) -> None:
    """Security pass M2: never a model-built query, path or fragment before the request is complete."""
    assert early_gate.opening_batch((extra("open_url", url=url),)) is None
    assert early_gate.opening_batch((extra("open_url", url="https://example.com"),)) is not None


async def test_a_cancel_between_steps_halts_the_rest() -> None:
    """Security pass M1: an Esc mid-batch: the step in flight lands, nothing after it runs."""
    provider = FakeCu()
    run = rig(provider)
    cancel = early_act.Cancel()
    act = actor(run)
    shot_state = State()
    from hc.cu.calls import capture

    await capture(client(run), shot_state)
    sent_before = len(run.link.of("input"))
    orig = run.link.send

    async def send(message: Any) -> None:
        await orig(message)
        if message.type == "input":
            cancel.cancel()  # the Esc arrives while the first step lands

    run.link.send = send  # type: ignore[method-assign]
    run.link.sender._send = send  # type: ignore[union-attr]
    got = await act(shot_state, client(run), (LAUNCH, URL), cancel)
    assert len(run.link.of("input")) - sent_before == 1
    assert got is not None and got.results[1].text.startswith("Not executed")


async def test_an_error_after_a_post_still_reports_what_ran() -> None:
    """Security pass M6: a step that raises after an earlier one landed: the batch counts as ran."""
    provider = FakeCu()
    run = rig(provider)
    state = State()
    from hc.cu.calls import capture

    await capture(client(run), state)
    calls_seen: list[str] = []
    real = early_act.EarlyRunner.run

    async def flaky(self: Any, call: dict[str, Any]) -> Any:
        calls_seen.append(call["name"])
        if len(calls_seen) == 2:
            raise RuntimeError("boom")
        return await real(self, call)

    early_act.EarlyRunner.run = flaky  # type: ignore[method-assign]
    try:
        got = await actor(run)(state, client(run), (LAUNCH, URL), early_act.Cancel())
    finally:
        early_act.EarlyRunner.run = real  # type: ignore[method-assign]
    assert got is not None and got.posted == 1 and got.results[1].is_error


async def test_early_steps_count_toward_the_run_step_cap() -> None:
    """Security pass M7: with max_steps 1 the early launch uses the only step; the next one is capped."""
    provider = FakeCu((LAUNCH,), (call("left_click", coordinate=[5, 5]),), "Done.")
    run = rig(provider)
    prewarm = await early(run, "open safari and")
    await play(run, "open Safari and", prewarm=prewarm, max_steps=1)
    assert inputs(run) == ["launch"]


async def test_the_early_session_takes_the_decisions_job_and_a_cancel_halts_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Security pass M4: built like a task's session (the route's decisions job) and halted by a cancel."""
    from types import SimpleNamespace

    from hc.session import early_session

    class Fake:
        replaced = False
        halted = 0
        apps = None

        def halt(self) -> None:
            self.halted += 1

        async def aclose(self) -> None:
            return None

    fake, seen = Fake(), {}
    cancel = early_act.Cancel()

    def build(**kw: Any) -> Any:
        seen.update(kw)
        return fake

    async def run_early(*args: Any) -> Any:
        cancel.cancel()  # an Esc while the step runs
        return None

    monkeypatch.setattr(early_session, "build_session", build)
    monkeypatch.setattr(early_session.early_act, "run", run_early)
    monkeypatch.setattr(early_session.task_apps, "for_session", lambda *a, **k: None)
    monkeypatch.setattr(early_session.task_apps, "bound", lambda router, apps: contextlib.nullcontext())
    tree = SimpleNamespace(live=lambda: True, tasks=SimpleNamespace(busy=False, task_seq=3),
                           switch=SimpleNamespace(stopped=False), cfg=SimpleNamespace(clock=FakeClock()),
                           act_sender=lambda link: "sender")  # fmt: skip
    link = SimpleNamespace(issuer="keys", timing=None, authed=SimpleNamespace(result=lambda: None))
    ctx = SimpleNamespace(bundle_id="com.apple.Safari", app="Safari")
    state = SimpleNamespace(shot=SimpleNamespace(result=SimpleNamespace(body=SimpleNamespace(context=ctx))))
    decisions = object()
    act = early_session.actor(tree, link, SimpleNamespace(inbox=None), frozenset(), None)
    await act(state, None, (LAUNCH,), cancel, decisions)
    assert seen["decisions"] is decisions and seen["task_seq"] == 4 and seen["acts"] == "sender"
    assert fake.halted == 1 and fake.replaced
