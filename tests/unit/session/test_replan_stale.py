"""F050-2 (docs/sprints/F050.md § 1 G4, § 3 B9-B15; Rev 2 § 11.1, 11.4): a `stale` step re-plans from a fresh
look, at most twice per run; nothing else re-plans; the planner's note carries only two integers.

step_support rig (real ActSender, Gate, Dispatcher, tickets; fake client; a multi-turn fake planner).
"""

import re
from typing import Any

import pytest

from guardrails.action_path_drivers import YES, Case, rig
from hc.safety.focus_moved import STALE_TARGET
from hc.session import observe_text
from hc.session import run_text as text
from hc.session.act_send import NO_ANSWER
from hc.session.replan import MAX_STALE_REPLANS, note
from hc.session.stop import StopSwitch
from unit.session.run_support import CANARY, FakeLink, element, observation, turn
from unit.session.step_support import NO_REPLY, ROWS, Turns, at, live_rig, play, without

pytestmark = pytest.mark.asyncio
STALE = ("refused", "stale")
NOTE = re.compile(
    r"Your previous plan stopped before its step (\d+) because the screen changed\. (\d+) step\(s\)"
)


def notes(planner: Turns) -> list[tuple[int, int]]:
    found = []
    for request in planner.requests[1:]:
        match = NOTE.search(request.prompt)
        assert match is not None, "a re-plan prompt without the note"
        found.append((int(match.group(1)), int(match.group(2))))
    return found


async def test_the_note_is_fixed_text_and_two_integers() -> None:
    assert note(2, 1) == ("Your previous plan stopped before its step 2 because the screen changed. "
                          "1 step(s) of this task are done so far; the screen below shows the result. Plan "
                          "only what is left.")  # fmt: skip
    assert MAX_STALE_REPLANS == 2


# --- B10 (F050-2): the client's `stale` re-plans ------------------------------------------------------------


async def test_client_stale_re_plans() -> None:
    run = live_rig(results=[STALE])
    planner = Turns(["tap e8", "tap e9"], ["tap e12"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK, done.err
    assert len(planner.requests) == 2 and planner.requests[0].turn != planner.requests[1].turn  # mutant M15
    assert run.link.types() == ["observe", "observe", "act", "observe", "observe", "act"]  # e9 never sent
    assert [m.body.step for m in run.link.observe_messages()] == [False, True, False, True]
    assert notes(planner) == [(1, 0)]
    assert f"[cli · Notes] {text.replanning(1, 1)}" in done.err


async def test_one_verified_then_stale_on_step_2() -> None:  # B10b, mutant M21
    run = live_rig(results=[("verified", None), STALE])
    planner = Turns(["tap e8", "tap e9"], ["tap e12"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK and notes(planner) == [(2, 1)]


async def test_the_done_count_is_cumulative_across_re_plans() -> None:  # B10c
    run = live_rig(results=[("verified", None), STALE, ("verified", None), STALE])
    planner = Turns(["tap e8", "tap e9"], ["tap e12", "tap e9"], ["tap e12"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK and notes(planner) == [(2, 1), (2, 2)]


async def test_say_and_ask_lines_dont_count_as_steps() -> None:
    run = live_rig(results=[STALE])
    planner = Turns(['say "on it"', "tap e8"], ["tap e12"])
    await play(run, planner)
    assert notes(planner) == [(1, 0)]


# --- B9: the brain's own stale (the target's fingerprint is gone in the step observe) ----------------------


async def test_brain_side_stale_target_re_plans_with_no_ticket() -> None:
    run = live_rig(change=at(1, without("e8")))
    planner = Turns(["tap e8"], ["tap e9"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK and run.denied_rules() == [STALE_TARGET]
    assert run.link.types() == ["observe", "observe", "observe", "observe", "act"]
    assert len(planner.requests) == 2 and notes(planner) == [(1, 0)]


# --- B11, B12: bounded, and only stale re-plans -------------------------------------------------------------


async def test_re_plan_is_bounded() -> None:  # mutant M8
    run = live_rig(results=[STALE, STALE, STALE, STALE])
    planner = Turns(["tap e8"])
    done = await play(run, planner)
    assert done.code == text.EXIT_TURN and len(planner.requests) == MAX_STALE_REPLANS + 1
    assert done.err[-1] == f"[cli · Notes] {text.REPLAN_CAP}"


@pytest.mark.parametrize("answer", [
    ("refused", "secure_field"), ("refused", "focus_changed"), ("refused", "wrong_app"), ("refused", "busy"),
    ("refused", "expired"), ("failed", "unsupported"), ("unverifiable", None), NO_REPLY,
    ("failed", "stale"), ("failed", "mismatch"),  # F058 v1.6: a failed insert ends the turn (F061/F067 retry)
])  # fmt: skip
async def test_only_stale_re_plans(answer: tuple[str, str | None]) -> None:  # mutant M9
    run = live_rig(results=[answer], act_timeout_s=0.05)
    planner = Turns(["tap e8", "tap e9"])
    done = await play(run, planner)
    assert done.code == text.EXIT_TURN and len(planner.requests) == 1
    if answer == NO_REPLY:
        assert any(NO_ANSWER in line or "no answer" in line for line in run.printed)


# --- B13: the note carries no screen text -------------------------------------------------------------------


async def test_the_note_carries_no_screen_text() -> None:
    rows = [*ROWS, element("e20", "AXStaticText", CANARY, value=CANARY)]
    run = live_rig(rows=rows, results=[STALE])
    planner = Turns(["tap e8"], ["tap e9"])
    done = await play(run, planner)
    first, second = (r.prompt for r in planner.requests)
    assert first.count(CANARY) == second.count(CANARY) > 0  # only the SCREEN fence has it (mutant M10)
    match = NOTE.search(second)
    assert match is not None and CANARY not in second[match.start() : match.start() + 300]
    assert CANARY not in "\n".join(done.out + done.err)


# --- B14, B15: stop during a re-plan; lines and costs per run -----------------------------------------------


async def test_stop_during_re_plan() -> None:
    run = live_rig(results=[STALE])
    run.link.after_act[0] = lambda: run.session.stop_switch.stop("gesture")
    planner = Turns(["tap e8"], ["tap e9"])
    done = await play(run, planner)
    assert done.code == text.EXIT_STOPPED and len(planner.requests) == 1
    assert run.link.types() == ["observe", "observe", "act"]


async def test_re_plan_lines_and_costs() -> None:
    run = live_rig(results=[STALE])
    planner = Turns(["tap e8"], ["tap e9"])
    done = await play(run, planner)
    humans = [line for line in done.out if not line.startswith("{")]
    assert sum(" timing: " in line for line in humans) == 1  # one per planner turn that ran to its end
    assert sum("observed " in line for line in humans) == 2  # one per planner turn
    assert sum("estimate" in line for line in humans) == 1  # one cost line per run
    costs = [row for row in run.spans.rows if row.get("span") == "cost"]
    assert len(costs) == 2  # each planner call priced once


# --- B20: the re-plan's observe never plans from a stale copy -----------------------------------------------


async def test_the_re_plan_observe_skips_a_stale_copy() -> None:
    run = live_rig(results=[STALE])
    run.link.before_reply[2] = [run.link.reply]  # the turn-1 observation (gen 41) arrives first
    planner = Turns(["tap e8"], ["tap e9"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK
    acts = run.link.act_messages()
    assert [a.body.gen for a in acts] == [41, 43]  # the second turn planned from gen 43, never from 41


async def test_the_re_plan_observe_with_only_a_stale_copy_exits_6() -> None:
    run = live_rig(results=[STALE], change=lambda i, body: None if i == 2 else body)
    run.link.before_reply[2] = [run.link.reply]
    planner = Turns(["tap e8"], ["tap e9"])
    done = await play(run, planner)
    assert done.code == observe_text.EXIT_NO_OBSERVATION and len(planner.requests) == 1


# --- B17 (I4): a confirm action after a re-plan gets a new card ---------------------------------------------


class ChangingLink(FakeLink):
    """FakeLink whose observe number `drop_at` lacks e8's row (a brain-side stale_target)."""

    def __init__(self, reply: Any, drop_at: int) -> None:
        super().__init__(reply)
        self.drop_at = drop_at

    async def send(self, message: Any) -> None:
        if getattr(message, "type", None) == "observe" and self.observes == self.drop_at:
            self.sent.append(message)
            body = self.reply.body.model_copy(update={"gen": self.reply.body.gen + self.observes,
                                                      "elements": [e for e in self.reply.body.elements
                                                                   if e.ref != "e8"]})  # fmt: skip
            self.observes += 1
            await self.inbox.handle(self.reply.model_copy(update={"body": body}))
            return
        await super().send(message)


async def test_a_confirm_action_after_a_re_plan_gets_a_new_card(monkeypatch: pytest.MonkeyPatch) -> None:
    r = rig(monkeypatch, Case("yes twice", ("tap e5", "tap e8"), 2, answers=(YES, YES), wired=True))
    rows = [element("e5", "AXButton", "Send"), element("e8", "AXButton", "Bold")]
    # observes: 0 turn 1 · 1 step e5 · 2 re-check e5 · 3 step e8 (e8 gone: stale) · 4 turn 2 · 5 step e5
    # · 6 re-check e5
    link = ChangingLink(observation(elements=rows), drop_at=3)
    planner = Turns(["tap e5", "tap e8"], ["tap e5"])
    done = await turn(planner, session=r.session, link=link, confirm=r.live_confirm())  # type: ignore[arg-type]
    if r.log.errors:
        raise r.log.errors[0]
    assert done.code == text.EXIT_OK, done.err
    assert len(planner.requests) == 2
    shown = r.queue._prompter.shown  # type: ignore[attr-defined]
    assert len(shown) == 2  # a second card, never a carried-over grant (mutant M20)
    assert len(r.log.grants) == 2
    assert r.log.grants[0].decision.decision_id != r.log.grants[1].decision.decision_id
    tickets = [t.ticket for t in r.log.minted]
    assert len(tickets) == len(set(tickets)) == 2
    assert not r.session.held and r.session.barrier._held == {}


_ = StopSwitch
