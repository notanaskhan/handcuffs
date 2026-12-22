"""F183: the Live must-approve card in `hc run`, test steps 1-7 (docs/sprints/F183.md § 3, Rev 2).

Wired Live turns on the action-path rig (unit.session.live_confirm_support.Rec): the real Gate, ConfirmQueue,
ScriptedPrompter, FakeAsyncClock, FakeLink client and the production wiring (`run_once` →
`LiveConfirm.resolve` → `Session.submit_confirmed`).
"""

import asyncio
import json
from collections.abc import Callable
from typing import Any

import pytest

from guardrails.action_path_drivers import CONFIRMED, NO, SUBMIT, YES, Case
from hc.core.action import Verb
from hc.safety.focus_moved import FOCUS_MOVED, RECHECK_FAILED, UNREACHABLE
from hc.safety.gate import Outcome
from hc.session import observe_text
from hc.session import run_text as text
from hc.session.confirm import COUNTDOWN_S, TIMEOUT_S
from hc.session.confirm_render import HEADER, HEADS_UP_HEADER
from hc.session.confirm_types import NoAnswer
from hc.wire.observe import ObservationBody
from unit.session.live_confirm_support import Rec, no_cost_line, readies, records
from unit.session.run_support import action
from unit.session.support import HANG, settle


@pytest.fixture(autouse=True)
def _one_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    """web-act: a moved focus or a failed re-check now re-plans from a fresh look (within the stale cap); these
    tests pin the first turn's refusal, so the cap is 0 here (the re-plan itself: test_replan_after_wait.py)."""
    from hc.session import run_loop

    monkeypatch.setattr(run_loop, "MAX_STALE_REPLANS", 0)

pytestmark = pytest.mark.asyncio


# --- step 1: y -> re-observe -> exactly one ticket through submit_confirmed ---------------------------------


async def test_yes_goes_through_submit_confirmed(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Rec(monkeypatch, Case("yes", ("tap e5", "tap e8"), 2, answers=(YES,), wired=True))
    run = await rec.play("tap e5", "tap e8")
    r = rec.r
    assert run.code == text.EXIT_OK, run.err
    assert [(e, a.target, d.event) for e, a, d in r.log.submits] == [
        (SUBMIT, "e5", "held"), (CONFIRMED, "e5", "ready"), (SUBMIT, "e8", "ready")]  # fmt: skip
    assert len(r.log.grants) == 1 and len(r.log.minted) == 2
    confirmed = r.log.submits[1][2]
    assert (
        confirmed.ticket is r.log.minted[0]
        and r.log.grants[0].decision.decision_id == confirmed.ticket.decision_id
    )
    # F051: the turn's, the step observe for e5, the F179 re-check after the Yes, the step observe for e8
    assert run.link.types().count("observe") == 4
    assert "estimate" in "".join(run.out)  # a finished turn prints its cost line as before
    (card,) = r.queue._prompter.shown  # type: ignore[attr-defined]
    assert HEADER in card and "action: tap e5" in card
    assert card.index("action: tap e5") < card.index("why:") < card.index("Send")  # trusted lines first


# --- step 2: anything but an exact y cancels; the rest of the turn is dropped ------------------------------

CANCELS = [
    pytest.param(NO, "you said no", id="n"),
    pytest.param(b"N\n", "you said no", id="N"),
    pytest.param(b"Y \n", "the answer wasn't y", id="Y-space"),
    pytest.param(b"yes\n", "the answer wasn't y", id="yes"),
    pytest.param(b"\n", "the answer wasn't y", id="empty"),
    pytest.param(b"y", "the answer wasn't y", id="y-no-newline"),
    pytest.param(b"y\r\n", "the answer wasn't y", id="y-crlf"),
    pytest.param(NoAnswer.EOF, "the answer wasn't y", id="eof"),
    pytest.param(NoAnswer.TOO_LONG, "the answer wasn't y", id="too-long"),
    pytest.param(NoAnswer.UNAVAILABLE, "couldn't confirm safely", id="no-tty-or-piped"),
]


@pytest.mark.parametrize(("answer", "why"), CANCELS)
async def test_cancels_end_the_turn_with_zero_acts(monkeypatch: pytest.MonkeyPatch, answer: object,
                                                   why: str) -> None:  # fmt: skip
    rec = Rec(monkeypatch, Case("cancel", ("tap e5", "tap e8"), 0, answers=(answer,), wired=True))
    run = await rec.play("tap e5", "tap e8")
    # F067 security review (MEDIUM): e5 is a Send card (one-tap), so a no or other input pauses the task
    # (exit 11, the paused record) instead of re-planning; "couldn't confirm safely" ends it as before.
    paused = why != "couldn't confirm safely"
    assert run.code == text.EXIT_TURN
    assert len(rec.decided()) == 1  # the second line is never gated
    assert rec.r.log.minted == [] and rec.r.log.built == [] and rec.confirmed_calls() == 0
    assert [line for line in run.out if "declined:" in line] == [
        f"{text.who('cli', 'Notes')} declined: {why}; nothing was done and the rest of this task was dropped."
    ]
    (record,) = [x for x in records(run) if x["event"] == "declined"]
    assert record["action_id"] == str(rec.r.log.submits[0][1].id) and record["agent"] == "agt_cli"
    assert [x["why"] for x in records(run) if x["event"] == "paused"] == (["declined"] if paused else [])
    assert no_cost_line(run)
    assert rec.r.session.held is False and rec.out.held is False


async def test_silence_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Rec(monkeypatch, Case("silence", ("tap e5", "tap e8"), 0, answers=(HANG,), wired=True))
    task = rec.task("tap e5", "tap e8")
    await rec.card_up()
    rec.r.clock.advance(TIMEOUT_S)
    run = await task
    # F067 security review (LOW): a timed-out card pauses (absence isn't a decision), never re-plans
    assert run.code == text.EXIT_TURN and len(rec.decided()) == 1 and rec.r.log.minted == []
    assert any(
        "declined: no answer in 30 s" in line and line.endswith("task was dropped.") for line in run.out
    )
    assert [x["why"] for x in records(run) if x["event"] == "paused"] == ["declined"]
    assert [s["outcome"] for s in rec.spans.rows if s["span"] == "confirm"] == ["timeout"]


# --- step 3: stop while the card is up ----------------------------------------------------------------------


@pytest.mark.parametrize(("source", "code"), [("gesture", text.EXIT_STOPPED), ("signal", text.EXIT_STOPPED),
                                              ("peer_lost", 6)])  # fmt: skip
async def test_stop_during_card(monkeypatch: pytest.MonkeyPatch, source: str, code: int) -> None:
    rec = Rec(monkeypatch, Case("stop", ("tap e5", "tap e8"), 0, answers=(HANG,), wired=True))
    task = rec.task("tap e5", "tap e8")
    await rec.card_up()
    rec.r.session.stop_switch.stop(source)
    run = await task
    await settle()
    assert run.code == code
    assert rec.r.log.minted == [] and len(rec.decided()) == 1 and rec.confirmed_calls() == 0
    assert "Confirmation cancelled: stopped." in rec.r.queue._prompter.notices  # type: ignore[attr-defined]
    logged = [json.loads(x) for x in rec.stdout.getvalue().splitlines() if x.startswith("{")]
    assert [x["event"] for x in logged] == ["cancelled_by_stop"]
    assert rec.r.session.held is False and rec.out.held is False
    assert [s["outcome"] for s in rec.spans.rows if s["span"] == "confirm"] == ["stopped"]


async def test_stop_before_the_card_asks_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Rec(monkeypatch, Case("stopped", ("tap e5",), 0, answers=(YES,), wired=True))
    rec.r.queue.cancel_all()  # what a registered stop does to the queue
    run = await rec.play("tap e5")
    assert rec.prompts() == 0 and rec.r.log.minted == [] and run.code == text.EXIT_STOPPED


# --- step 4: input and output held while the card is up -----------------------------------------------------


async def test_input_held_while_card_up(monkeypatch: pytest.MonkeyPatch) -> None:
    answer: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
    rec = Rec(monkeypatch, Case("hold", ("tap e5",), 0, answers=(answer,), wired=True))
    task = rec.task("tap e5")
    await rec.card_up()
    assert rec.r.session.held is True
    other = asyncio.create_task(rec.r.session.submit(action(Verb.TAP, "e8", n=9)))
    await settle()
    assert not other.done() and len(rec.decided()) == 1  # gated only once the card closes
    answer.set_result(NO)
    await task
    await asyncio.wait_for(other, 2)
    assert rec.r.session.held is False


async def test_input_held_then_refused_on_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Rec(monkeypatch, Case("hold-stop", ("tap e5",), 0, answers=(HANG,), wired=True))
    task = rec.task("tap e5")
    await rec.card_up()
    other = asyncio.create_task(rec.r.session.submit(action(Verb.TAP, "e8", n=9)))
    await settle()
    assert not other.done()
    rec.r.session.stop_switch.stop("gesture")
    await task
    assert (await asyncio.wait_for(other, 2)).event == "denied" and len(rec.decided()) == 1


@pytest.mark.parametrize("end", ["answer", "stop", "cancel"])
async def test_output_held_while_card_up(monkeypatch: pytest.MonkeyPatch, end: str) -> None:
    answer: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
    rec = Rec(monkeypatch, Case("out", ("tap e5",), 0, answers=(answer,), wired=True))
    task = rec.task("tap e5")
    await rec.card_up()
    for n in range(600):  # more than any cap would keep: nothing is dropped
        rec.out.line(rec.stdout, f"line {n}")
    assert rec.stdout.getvalue() == ""
    if end == "answer":
        answer.set_result(NO)
        await task
    elif end == "stop":
        rec.r.session.stop_switch.stop("gesture")
        await task
    else:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    shown = rec.stdout.getvalue().splitlines()
    assert shown[:600] == [f"line {n}" for n in range(600)]
    if end == "stop":
        assert [json.loads(x)["event"] for x in shown[600:] if x.startswith("{")] == ["cancelled_by_stop"]
    assert rec.out.held is False and rec.r.session.held is False


# --- step 5: a heads-up is a must-approve card in the CLI ---------------------------------------------------


async def test_heads_up_shown_as_must(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Rec(monkeypatch, Case("heads-up", ("tap e10",), 0, answers=(HANG,), wired=True))
    task = rec.task("tap e10")
    await rec.card_up()
    assert rec.r.log.decisions[0][1].outcome is Outcome.CONFIRM_HEADS_UP
    (card,) = rec.r.queue._prompter.shown  # type: ignore[attr-defined]
    assert HEADER in card and HEADS_UP_HEADER not in card
    rec.r.clock.advance(COUNTDOWN_S + 0.01)  # a countdown would have gone ahead here
    await settle()
    assert not task.done() and rec.r.log.minted == []
    rec.r.clock.advance(TIMEOUT_S)
    run = await task
    # F067 security review (LOW): a timed-out card pauses the task (exit 11), whatever its class
    assert run.code == text.EXIT_TURN and rec.r.log.minted == []


async def test_heads_up_yes_is_one_act(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Rec(monkeypatch, Case("heads-up yes", ("tap e10",), 1, answers=(YES,), wired=True))
    run = await rec.play("tap e10")
    assert run.code == text.EXIT_OK and len(rec.r.log.minted) == 1 and len(readies(rec.r)) == 1


# --- step 6 / R6 c: the app changed while the card waited ---------------------------------------------------


def focus_moved(body: ObservationBody) -> ObservationBody:
    elements = []
    for e in body.elements:
        flags = [f for f in e.flags if f != "focused"]
        if e.ref == "e8":
            flags.append("focused")
        elements.append(e.model_copy(update={"flags": flags}))
    return body.model_copy(update={"elements": elements})


def other_pid(body: ObservationBody) -> ObservationBody:
    return body.model_copy(update={"app": body.app.model_copy(update={"pid": 9999})})


def not_ok(body: ObservationBody) -> ObservationBody:
    return body.model_copy(update={"reach": "not_running"})


@pytest.mark.parametrize(("change", "line", "code"), [
    (focus_moved, text.REPLAN_CAP, text.EXIT_TURN),  # web-act: these re-plan (the cap is 0 here)
    (other_pid, text.REPLAN_CAP, text.EXIT_TURN),
    (not_ok, observe_text.reach_line("not_running", "Notes"), observe_text.EXIT_UNREACHABLE),  # F051: exit 4
], ids=["focus-moved", "relaunched", "quit"])  # fmt: skip
async def test_app_changed_during_card(monkeypatch: pytest.MonkeyPatch, change: Callable[..., Any],
                                       line: str, code: int) -> None:  # fmt: skip
    answer: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
    rec = Rec(monkeypatch, Case("moved", ("tap e5", "tap e8"), 0, answers=(answer,), wired=True))
    task = rec.task("tap e5", "tap e8")
    await rec.card_up()
    reply = rec.link.reply
    assert reply is not None
    rec.link.reply = reply.model_copy(update={"body": change(reply.body)})
    answer.set_result(YES)
    run = await task
    assert run.code == code and rec.r.log.minted == [] and rec.r.log.built == []
    # F051: the turn's, the step observe for e5 (before the card), the F179 re-check after the Yes
    assert run.link.types().count("observe") == 3 and "act" not in run.link.types()
    assert sum(line in x for x in run.err) == 1
    assert rec.r.session.replan in (FOCUS_MOVED, RECHECK_FAILED, UNREACHABLE) and len(rec.decided()) == 1


# --- step 7: single use -------------------------------------------------------------------------------------


async def test_grant_replay_mints_nothing_more(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Rec(monkeypatch, Case("replay", ("tap e5",), 1, answers=(YES,), wired=True))
    await rec.play("tap e5")
    (grant,) = rec.r.log.grants
    first = rec.r.log.submits[1][1]
    again = await rec.r.session.submit_confirmed(grant, first)
    assert again.event != "ready" and len(rec.r.log.minted) == 1


async def test_duplicate_line_needs_its_own_yes(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same line twice is two decisions and two cards (F011 dedupes stream replays, not equal lines):
    a Yes on the first never covers the second."""
    rec = Rec(monkeypatch, Case("dup", ("tap e5", "tap e5"), 1, answers=(YES, NO), wired=True))
    run = await rec.play("tap e5", "tap e5")
    # F067 security review (MEDIUM): a No on a Send card pauses the task (exit 11), never re-plans
    assert run.code == text.EXIT_TURN and rec.prompts() == 2 and len(rec.r.log.minted) == 1
