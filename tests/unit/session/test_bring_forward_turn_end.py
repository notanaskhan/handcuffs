"""F053 evaluator FAIL items 4-7 (and the re-check's optional LOW) on an armed Live `hc run` turn.

4. `bring_back` at every turn end that has a hold, with the run's exit code; none without a hold.
5. One bring-forward per task, also across a re-plan whose first observe says off_stage.
6. The named tests: the app tree never brings forward, a bring-forward and an act of one agent are serialised,
   a slow `bring_forward_done` inside the window is used.
7. A confirm card during a hold: the hold ends first (home back before the card is shown, so `y⏎` can't land
   in the held app), and the approved act then re-brings through the gate.
"""

import ast
import asyncio
from pathlib import Path
from typing import Any

import pytest

from hc.cli.out_hold import OutputHold
from hc.core.ids import AgentId
from hc.core.refs import AgentRef
from hc.observe.table import ElementTable
from hc.providers.vision import VisionRefused
from hc.session import run_once
from hc.session import run_text as text
from hc.session.bring_forward import focus_action
from hc.session.confirm import ConfirmQueue
from hc.session.live_confirm import LiveConfirm
from hc.session.observe_once import Target
from unit.session.bf_support import BfLink, Recording, back, body_for, done, live_session, run
from unit.session.support import FakeAsyncClock, ScriptedPrompter

# ADR 0066: the relaxed classes (delete, quit, high-risk apps) are the asking action here: [asks] on.
pytestmark = [pytest.mark.asyncio, pytest.mark.asks_on]
ROOT = Path(__file__).parents[3]


def write_line(stream: Any, line: str) -> None:
    stream.write(line + "\n")


class VisionRefusing(Recording):
    def stream(self, request: Any) -> Any:
        raise VisionRefused(job="planner", provider="fake", model="fake-model", source="provider")


# --- 4: bring_back at every turn end with a hold ------------------------------------------------------------


async def _exit_case(case: str, monkeypatch: pytest.MonkeyPatch) -> tuple[int, BfLink]:
    if case == "0":
        link = BfLink(["off_stage", "ok"])
        return (await run(link, "tap e1")).code, link
    if case == "4":
        link = BfLink(["off_stage", "off_stage"])
        return (await run(link, "tap e1")).code, link
    if case == "6":
        link = BfLink(["off_stage", "ok"])
        real = link.send

        async def send(message: Any) -> None:
            await real(message)
            if getattr(message, "type", None) == "bring_forward":
                link.lost.set()
                link.reaches = []  # the client is gone: nothing more is answered

        link.send = send  # type: ignore[method-assign]
        session, printed, sender = live_session(link=link)
        sender._send = send
        return (await run(link, "tap e1", session=session, printed=printed)).code, link
    if case == "11":
        link = BfLink(["off_stage", "ok"], act_status="failed", act_reason="no_effect")
        return (await run(link, "tap e1")).code, link
    if case == "12":
        link = BfLink(["off_stage", "ok"])
        session, printed, _ = live_session(link=link)
        session.claims.claim(AgentRef(id=AgentId("agt_other"), name="Other"), session.target)
        return (await run(link, "tap e1", session=session, printed=printed)).code, link
    if case == "14":
        link = BfLink(["off_stage", "ok"], pids=[4242, None])
        return (await run(link, "tap e1", private=True)).code, link
    if case == "16":
        link = BfLink(["off_stage", "ok"])
        return (await run(link, provider=VisionRefusing([]))).code, link
    assert case == "exception"
    link = BfLink(["off_stage", "ok"])

    def boom(*_: Any, **__: Any) -> Any:
        raise RuntimeError("a bug")

    monkeypatch.setattr(run_once, "build_planner_prompt", boom)
    return (await run(link, "tap e1")).code, link


@pytest.mark.parametrize(("case", "code", "backs"), [
    ("0", 0, 1), ("4", 4, 1), ("6", 6, 1), ("11", 11, 1), ("12", 12, 0), ("14", 14, 1), ("16", 16, 1),
    ("exception", 11, 1),
])  # fmt: skip
async def test_turn_end_sends_bring_back_for_every_exit(
    case: str, code: int, backs: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    got, link = await _exit_case(case, monkeypatch)
    assert got == code
    assert link.types().count("bring_back") == backs
    if backs:
        assert link.of("bring_back")[0].body.action_id == link.of("bring_forward")[0].body.action_id


# --- 5: one per task, across a re-plan ----------------------------------------------------------------------


async def test_a_replan_that_sees_off_stage_never_brings_forward_again() -> None:
    link = BfLink(["off_stage", "ok", "ok", "off_stage"], act_status="refused", act_reason="stale")
    result = await run(link, "tap e1")
    assert link.types().count("bring_forward") == 1
    assert link.types().count("observe") >= 4  # the re-plan's turn observe happened and said off_stage
    assert result.code == 4


# --- 6: the named tests -------------------------------------------------------------------------------------


async def test_app_tree_never_brings_forward() -> None:
    """The app tree's session (hc.cli.app_turn, F185) gets its Live reader and act sender only from F120's
    seams, `Tree.live` / `Tree.act_sender` (pinned by G-C6 as F120 replaced it): a Rehearsal TreeLive is
    never Live and has no sender, so it never brings forward."""
    source = (ROOT / "brain/hc/cli/app_turn.py").read_text(encoding="utf-8")
    calls = [n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call)
             and getattr(n.func, "id", None) == "build_session"]  # fmt: skip
    wanted = {"live": "tree.live", "acts": "tree.act_sender(link)"}
    assert calls and all({k.arg: ast.unparse(k.value) for k in c.keywords if k.arg in wanted} == wanted
                         for c in calls)  # fmt: skip
    from hc.cli.app_live import TreeLive
    from hc.session.stop import StopSwitch

    rehearsal = TreeLive(StopSwitch(), capable=False, clock=None, sleep=asyncio.sleep)
    assert rehearsal() is False and rehearsal.sender is None
    assert rehearsal.build_sender(None, lambda _: None) is None
    link = BfLink(["off_stage"])
    session, printed, _ = live_session(link=link, live=False)
    result = await run(link, "tap e1", session=session, printed=printed)
    assert link.types() == ["observe"] and result.code == 4


async def test_bring_forward_and_act_serialised() -> None:
    """One agent's bring-forward holds the session's per-agent lock until its answer: no act of that agent
    can be gated or sent meanwhile (the client's focus lease is the second line)."""
    link = BfLink(["off_stage", "ok"], bring=lambda m: None)
    session, _, sender = live_session(link=link)
    sender._bring_wait_s = 5
    assert session.claim_target() is None  # run_turn claims before any decision
    off = body_for("off_stage", 41).body
    session.begin_turn(ElementTable.from_observation(off), frozenset(), pid=4242, language=None)
    action = focus_action(session, 4242, Target(name="Notes", bundle_id="com.apple.Notes"))
    task = asyncio.create_task(session.submit(action))
    for _ in range(200):
        if "bring_forward" in link.types():
            break
        await asyncio.sleep(0)
    assert session._lock(action).locked(), "the bring-forward holds the agent's lock while it waits"
    sender.bring_results.deliver(done(link.of("bring_forward")[0].body.action_id))
    await asyncio.wait_for(task, 2)
    assert not session._lock(action).locked()


async def test_slow_done_inside_window_is_used() -> None:
    """A `bring_forward_done` that arrives late but inside the wait (scaled: 0.2 s of 0.3 s) is used."""
    link = BfLink(["off_stage", "ok"], bring=lambda m: None)
    session, printed, sender = live_session(link=link)
    sender._bring_wait_s = 0.3
    real = link.send

    async def send(message: Any) -> None:
        await real(message)
        if getattr(message, "type", None) == "bring_forward":

            async def late() -> None:
                await asyncio.sleep(0.2)
                sender.bring_results.deliver(done(message.body.action_id))

            asyncio.get_running_loop().create_task(late())

    link.send = send  # type: ignore[method-assign]
    sender._send = send
    result = await run(link, "tap e1", session=session, printed=printed)
    assert result.code == text.EXIT_OK
    assert any(line.startswith("brought Notes forward") for line in result.out)


# --- 7: a confirm card during a hold -----------------------------------------------------------------------


async def test_a_card_during_a_hold_ends_it_before_it_is_shown_then_rebrings() -> None:
    answer: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
    link = BfLink(["off_stage", "ok", "ok", "off_stage", "ok"])
    session, printed, _ = live_session(link=link)
    prompter = ScriptedPrompter([answer])
    queue = ConfirmQueue(prompter, clock=FakeAsyncClock())
    confirm = LiveConfirm(queue, session, armed=session._dispatcher.armed_now, out=OutputHold(write_line),
                          clock=FakeAsyncClock())  # fmt: skip
    task = asyncio.create_task(run(link, "keys cmd+q", session=session, printed=printed, confirm=confirm))
    for _ in range(500):
        if prompter.shown:
            break
        await asyncio.sleep(0.001)
    assert prompter.shown, "the card came up"
    at_card = link.types()
    assert at_card.count("bring_forward") == 1 and at_card.count("bring_back") == 1  # home back first
    assert at_card[-1] == "bring_back" or at_card.index("bring_back") > at_card.index("bring_forward")
    assert not session.focus.hold  # nothing is held while the user answers
    answer.set_result(b"y\n")
    result = await task
    types = link.types()
    second = [i for i, t in enumerate(types) if t == "bring_forward"][1]
    assert second > types.index("bring_back") and types.index("act") > second  # re-brought, then the act
    assert result.code == text.EXIT_OK, result.text()


async def test_no_rebring_after_the_user_moved_away() -> None:
    """Re-check LOW: if the card's bring_back came back left_alone/user_moved, the Yes doesn't pull the app
    back in front: one clear line and nothing is done."""
    link = BfLink(["off_stage", "ok", "ok", "off_stage", "ok"],
                  bring_back=lambda m: back(m.body.action_id, "left_alone", reason="user_moved"))  # fmt: skip
    session, printed, _ = live_session(link=link)
    prompter = ScriptedPrompter([b"y\n"])
    confirm = LiveConfirm(ConfirmQueue(prompter, clock=FakeAsyncClock()), session,
                          armed=session._dispatcher.armed_now, out=OutputHold(write_line),
                          clock=FakeAsyncClock())  # fmt: skip
    result = await run(link, "keys cmd+q", session=session, printed=printed, confirm=confirm)
    assert link.types().count("bring_forward") == 1 and "act" not in link.types()
    assert text.bf_line(text.BF_NOT_BACK, "Notes") in result.text()
