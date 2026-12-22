"""F179 (c): after any wait, armed Live re-observes before a ticket or a `ready`; a change re-plans.

Scripted Live sessions on the action-path rig (tests/guardrails/action_path_drivers.py): the real Gate,
ConfirmQueue, ScriptedPrompter and FakeAsyncClock, a FakeLink client and a scripted planner. The client's
answer to the re-observe is the turn's observation with a newer gen; "focus moved while the card waited" is
the same observation with another focused element (only re-observes see it: the turn's first observe came
before the wait).
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pytest

import hc.session.run_once as run_once
from guardrails import action_path_drivers as drivers
from guardrails.action_path_drivers import NO, YES, Case, Rig, rig
from hc.act.dispatcher import Dispatched
from hc.core.action import Verb
from hc.safety.focus_moved import FOCUS_MOVED, RECHECK_FAILED, UNREACHABLE
from hc.safety.stopped import STOPPED
from hc.session import observe_text
from hc.session import run_text as text
from hc.session.confirm_types import TIMEOUT_S
from hc.session.refocus import Judged
from hc.wire.observe import ObservationBody
from unit.session.run_support import Spans, Turn, action, element, lines, observation, turn
from unit.session.support import HANG


@pytest.fixture(autouse=True)
def _one_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    """web-act: a moved focus or a failed re-check now re-plans from a fresh look (within the stale cap); these
    tests pin the first turn's refusal, so the cap is 0 here (the re-plan itself: test_replan_after_wait.py)."""
    from hc.session import run_loop

    monkeypatch.setattr(run_loop, "MAX_STALE_REPLANS", 0)

pytestmark = pytest.mark.asyncio
Change = Callable[[ObservationBody], ObservationBody]
ROWS = [
    element("e5", "AXButton", "Send"),  # always_confirm.send: confirm_must
    element("e7", "AXTextArea", None, flags=("enabled", "focused", "editable")),  # focused when observed
    element("e8", "AXButton", "Bold"),  # a plain button: allowed
    element("e10", "AXButton", "Archive"),  # reversible change in Notes: heads-up
    element("e11", "AXTextField", "Title", flags=("enabled", "editable")),
]


def moved(body: ObservationBody) -> ObservationBody:
    """The same window, with focus moved from e7 to e11."""
    elements = []
    for e in body.elements:
        flags = [f for f in e.flags if f != "focused"]
        if e.ref == "e11":
            flags.append("focused")
        elements.append(e.model_copy(update={"flags": flags}))
    return body.model_copy(update={"elements": elements})


@dataclass
class Watch:
    """Event order across the wait, and how the re-observe answers. F051: every armed act step now observes;
    a step observe while the barrier is set is the F179 re-check (`observe`, `change` applies), any other is
    a plain step observe (`step`, answered unchanged)."""

    order: list[str] = field(default_factory=list)
    change: Callable[[ObservationBody], ObservationBody | None] | None = None

    def install(self, monkeypatch: pytest.MonkeyPatch, r: Rig) -> None:
        real = run_once._reobserver
        session = r.session

        def reobserver(*args: Any) -> Any:
            inner = real(*args)

            async def reobserve(*a: Any, **k: Any) -> ObservationBody | None:
                waited = session.barrier.waited
                self.order.append("observe" if waited else "step")
                body = await inner(*a, **k)
                return body if not waited or self.change is None or body is None else self.change(body)

            return reobserve

        monkeypatch.setattr(run_once, "_reobserver", reobserver)
        mark = session.mark_waited

        def waited() -> None:
            self.order.append("waited")
            mark()

        monkeypatch.setattr(session, "mark_waited", waited)
        dispatch_confirmed = session._dispatcher.dispatch_confirmed
        dispatch = session._dispatcher.dispatch

        async def confirmed_spy(*args: Any) -> Any:
            self.order.append("dispatch_confirmed")
            return await dispatch_confirmed(*args)

        async def dispatch_spy(*args: Any) -> Any:
            self.order.append("dispatch")
            return await dispatch(*args)

        monkeypatch.setattr(session._dispatcher, "dispatch_confirmed", confirmed_spy)
        monkeypatch.setattr(session._dispatcher, "dispatch", dispatch_spy)


async def play(r: Rig, *script: str) -> Turn:
    run = await turn(lines(*script), session=r.session, reply=observation(elements=ROWS))
    r.log.client = list(run.link.sent)
    if r.log.errors:
        raise r.log.errors[0]
    return run


def records(r: Rig) -> list[dict[str, Any]]:
    import json

    return [json.loads(line) for line in r.session.printed if line.startswith("{")]  # type: ignore[attr-defined]


def readies(r: Rig) -> list[Dispatched]:
    """F049: the dispatcher prints nothing for `ready` (act_send prints `acting:` after the write)."""
    return [result for _, _, result in r.log.submits if result.event == "ready"]


CARDS = [
    pytest.param(Case("must yes", ("tap e5",), 1, answers=(YES,)), id="must-yes"),
    pytest.param(Case("heads-up now", ("tap e10",), 1, answers=(YES,)), id="heads-up-now"),
    pytest.param(Case("heads-up expiry", ("tap e10",), 1, answers=(HANG,), during="expire"), id="expiry"),
]


@pytest.mark.parametrize("case", CARDS)
async def test_focus_moved_while_a_card_waited_refuses_and_replans(monkeypatch: pytest.MonkeyPatch,
                                                                   case: Case) -> None:  # fmt: skip
    r = rig(monkeypatch, case)
    watch = Watch(change=moved)
    watch.install(monkeypatch, r)
    run = await play(r, *case.script, "tap e8")
    assert readies(r) == [] and r.log.minted == [] and r.log.built == []
    assert [rec["rule_ids"][0] for rec in records(r) if rec["event"] == "denied"] == [FOCUS_MOVED]
    assert "act" not in run.link.types()
    # F051: the turn's, the step observe before the card, then one re-observe after the answer
    assert run.link.types().count("observe") == 3
    assert watch.order.index("waited") < watch.order.index("observe")
    assert "dispatch_confirmed" not in watch.order
    assert r.session.replan == FOCUS_MOVED
    assert run.code == text.EXIT_TURN and sum(text.REPLAN_CAP in line for line in run.err) == 1  # web-act
    assert len([a for _, a, _ in r.log.submits if a.target == "e8"]) == 0  # the rest of the turn is dropped


@pytest.mark.parametrize("case", CARDS)
async def test_focus_unchanged_gives_exactly_one_ready(monkeypatch: pytest.MonkeyPatch, case: Case) -> None:
    r = rig(monkeypatch, case)
    watch = Watch()
    watch.install(monkeypatch, r)
    run = await play(r, *case.script)
    assert len(readies(r)) == 1 and len(r.log.minted) == 1
    assert (
        watch.order.index("waited") < watch.order.index("observe") < watch.order.index("dispatch_confirmed")
    )
    assert r.session.replan is None and not r.session.barrier.waited
    assert run.code == text.EXIT_OK


async def test_after_an_ask_the_next_tap_re_observes_before_the_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    r = rig(monkeypatch, Case("ask", (), 1))
    watch = Watch()
    watch.install(monkeypatch, r)
    await play(r, 'ask "which one?"', "tap e8")
    assert len(readies(r)) == 1
    assert watch.order == ["dispatch", "observe", "dispatch"]  # ask, the re-check, then tap e8 to the gate


@pytest.mark.parametrize("change", [
    pytest.param(moved, id="focus moved"),
    pytest.param(lambda b: b.model_copy(update={"elements": [e for e in b.elements if e.ref != "e8"]}),
                 id="target gone"),
    pytest.param(lambda b: b.model_copy(update={"elements": [*b.elements, b.elements[2].model_copy(
        update={"ref": "e12"})]}), id="target twin"),
])  # fmt: skip
async def test_after_an_ask_a_changed_app_refuses(monkeypatch: pytest.MonkeyPatch, change: Change) -> None:
    r = rig(monkeypatch, Case("ask", (), 0))
    watch = Watch(change=change)
    watch.install(monkeypatch, r)
    await play(r, 'ask "which one?"', "tap e8")
    assert readies(r) == [] and r.log.minted == []
    assert watch.order == ["dispatch", "observe"]  # the tap never reached the gate
    assert records(r)[-1]["rule_ids"] == [FOCUS_MOVED]


async def test_after_a_wait_verb_the_next_tap_re_observes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Security review LOW: `wait` lets the app change too, so it marks the barrier like `ask`."""
    r = rig(monkeypatch, Case("wait", (), 0))
    watch = Watch(change=moved)
    watch.install(monkeypatch, r)
    await play(r, "wait 1", "tap e8")
    assert readies(r) == [] and watch.order == ["dispatch", "observe"]
    assert records(r)[-1]["rule_ids"] == [FOCUS_MOVED]


async def test_a_no_then_focus_moves_then_the_next_tap_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    r = rig(monkeypatch, Case("no", ("tap e5",), 0, answers=(NO,)))
    watch = Watch(change=moved)
    watch.install(monkeypatch, r)
    await play(r, "tap e5", "tap e8")
    assert readies(r) == [] and r.log.minted == []
    assert watch.order.count("waited") == 1 and watch.order.index("waited") < watch.order.index("observe")
    assert records(r)[-1]["rule_ids"] == [FOCUS_MOVED]


async def test_a_confirm_timeout_marks_the_wait_too(monkeypatch: pytest.MonkeyPatch) -> None:
    # The rig's "expire" hook advances the clock by the drivers' COUNTDOWN_S: make it run past TIMEOUT_S.
    monkeypatch.setattr(drivers, "COUNTDOWN_S", TIMEOUT_S + 1)
    r = rig(monkeypatch, Case("timeout", ("tap e5",), 0, answers=(HANG,), during="expire"))
    watch = Watch(change=moved)
    watch.install(monkeypatch, r)
    await play(r, "tap e5", "tap e8")
    assert r.log.grants == [] and readies(r) == []
    assert watch.order.index("waited") < watch.order.index("observe")
    assert records(r)[-1]["rule_ids"] == [FOCUS_MOVED]  # the tap after the timed-out card was re-checked


async def test_a_stop_while_the_card_waits_refuses_without_an_observe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    r = rig(monkeypatch, Case("stop", ("tap e5",), 0, answers=(HANG,), during="stop"))
    cancel_all = r.queue.cancel_all

    def stop_everything(*args: Any) -> Any:
        r.session.stop_switch.stop("gesture")
        return cancel_all(*args)

    monkeypatch.setattr(r.queue, "cancel_all", stop_everything)
    watch = Watch()
    watch.install(monkeypatch, r)
    await play(r, "tap e5", "tap e8")
    assert "waited" in watch.order and "observe" not in watch.order  # no re-check after the wait
    assert watch.order.count("step") == 1 and watch.order.index("step") < watch.order.index("waited")
    assert readies(r) == [] and r.log.minted == []


async def test_a_new_turn_clears_the_barrier(monkeypatch: pytest.MonkeyPatch) -> None:
    r = rig(monkeypatch, Case("ask", (), 0))
    r.session.mark_waited()
    held = action(Verb.TAP, "e5")
    r.session.barrier.remember(held, Judged(1, None, None))
    watch = Watch()
    watch.install(monkeypatch, r)
    await play(r, "tap e8")
    assert "observe" not in watch.order and watch.order.count("step") == 1 and len(readies(r)) == 1
    assert not r.session.barrier.waited and r.session.barrier.take(held) is None


FAILURES = [
    pytest.param(lambda b: None, id="no observation"),
    pytest.param(
        lambda b: b.model_copy(update={"app": b.app.model_copy(update={"pid": 9999})}), id="other pid"
    ),
    pytest.param(lambda b: b.model_copy(update={"gen": 0}), id="not newer"),
    # The turn's observation (the fixture) is gen 41: the judged gen. F051: the step observe before the card
    # now comes first, so "the re-observe's gen minus one" is no longer the judged gen; name it.
    pytest.param(lambda b: b.model_copy(update={"gen": 41}), id="equal gen"),
]


@pytest.mark.parametrize("change", FAILURES)
async def test_a_re_check_that_cant_be_trusted_refuses(monkeypatch: pytest.MonkeyPatch, change: Any) -> None:
    r = rig(monkeypatch, Case("yes", ("tap e5",), 0, answers=(YES,)))
    watch = Watch(change=change)
    watch.install(monkeypatch, r)
    run = await play(r, "tap e5")
    assert readies(r) == [] and r.log.minted == []
    assert records(r)[-1]["rule_ids"] == [RECHECK_FAILED]
    assert any(text.REPLAN_CAP in line for line in run.err)  # web-act: a re-plan (cap 0 here), not an end


async def test_an_off_stage_re_check_is_the_unreachable_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    """F051 (docs/sprints/F050.md § 11.2): reach not ok after a wait is `deny.unreachable` and exit 4 (was
    `deny.recheck_failed`, exit 11). Still no ticket and no act."""
    r = rig(monkeypatch, Case("yes", ("tap e5",), 0, answers=(YES,)))
    watch = Watch(change=lambda b: b.model_copy(update={"reach": "off_stage", "elements": []}))
    watch.install(monkeypatch, r)
    run = await play(r, "tap e5")
    assert readies(r) == [] and r.log.minted == []
    assert records(r)[-1]["rule_ids"] == [UNREACHABLE]
    assert run.code == observe_text.EXIT_UNREACHABLE
    assert run.err[-1] == observe_text.reach_line("off_stage", "Notes")


async def test_no_observer_wired_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    r = rig(monkeypatch, Case("yes", ("tap e5",), 0, answers=(YES,)))
    monkeypatch.setattr(run_once, "_reobserver", lambda *a: None)
    await play(r, "tap e5")
    assert readies(r) == [] and records(r)[-1]["rule_ids"] == [RECHECK_FAILED]


async def test_a_stop_during_the_re_observe_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    r = rig(monkeypatch, Case("yes", ("tap e5",), 0, answers=(YES,)))

    def stop_then_same(body: ObservationBody) -> ObservationBody:
        r.session.stop_switch.stop("gesture")
        return body

    Watch(change=stop_then_same).install(monkeypatch, r)
    await play(r, "tap e5")
    assert readies(r) == [] and r.log.minted == []
    assert STOPPED in [rec["rule_ids"][0] for rec in records(r) if rec["event"] == "denied"]


async def test_a_stop_during_a_re_observe_that_shows_moved_focus_is_still_stopped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    r = rig(monkeypatch, Case("yes", ("tap e5",), 0, answers=(YES,)))

    def stop_and_move(body: ObservationBody) -> ObservationBody:
        r.session.stop_switch.stop("gesture")
        return moved(body)

    Watch(change=stop_and_move).install(monkeypatch, r)
    await play(r, "tap e5")
    denied = [rec["rule_ids"][0] for rec in records(r) if rec["event"] == "denied"]
    assert readies(r) == [] and denied == [STOPPED] and FOCUS_MOVED not in denied
    assert r.session.replan is None


@pytest.mark.parametrize("live", [False, True])
async def test_rehearsal_and_unarmed_live_never_re_observe(
    monkeypatch: pytest.MonkeyPatch, live: bool
) -> None:
    r = rig(monkeypatch, Case("yes", ("tap e5",), 0, answers=(YES,)), live=live, armed=False)
    watch = Watch(change=moved)
    watch.install(monkeypatch, r)
    run = await play(r, 'ask "which?"', "tap e5", "tap e8")
    assert "observe" not in watch.order and "step" not in watch.order
    assert run.link.types().count("observe") == 1


async def test_the_re_check_records_one_span(monkeypatch: pytest.MonkeyPatch) -> None:
    r = rig(monkeypatch, Case("yes", ("tap e5",), 1, answers=(YES,)))
    spans_seen = Spans()
    r.session._timing = spans_seen  # the run's timing log (build_session(timing=link.timing) in the CLI)
    await play(r, "tap e5")
    spans = [row for row in spans_seen.rows if row.get("span") == "recheck"]
    assert len(spans) == 1 and spans[0]["outcome"] == "ok" and spans[0]["app"] == "com.apple.Notes"
    assert set(spans[0]) == {"agent", "span", "ms", "app", "outcome"}
