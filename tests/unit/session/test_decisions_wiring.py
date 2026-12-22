"""F092: the session's DecisionChecks (session/decisions_wiring.py), its turn, its spans and both stop paths.

Offline: the decisions model is a FakeProvider through the real ModelDecider; Live tests use a real ticket
issuer behind a spy; the 400 ms run on a FakeTimer.
"""

import asyncio
import dataclasses
from typing import Any

import pytest

from hc.core.action import Verb
from hc.core.clock import FakeClock
from hc.decide.checks import DecisionChecks
from hc.decide.fake import FakeDecider, Reply
from hc.providers.fake import Stall, Text
from hc.safety.gate import STAGE_TIMEOUT_S, GateDecision, Mode
from hc.safety.risk import MODEL_ASK
from hc.safety.stopped import STOPPED
from hc.session import run_text
from hc.session.decisions_wiring import DecisionRoute, build_checks, prompt_for, request_factory
from hc.session.session import Session
from hc.session.stop import StopSwitch
from unit.decide.check_support import CountingProvider, FakeTimer, addressed_q, answering, stale_q, step_q
from unit.decide.support import Spans as DecideSpans
from unit.decide.support import question
from unit.session.run_support import NOTES, Spans, action, lines, steady, turn
from unit.session.test_session_stop import LIVE_NOTES, issuer, records
from unit.session.test_session_submit import TABLE

# ADR 0066: the relaxed classes (delete, quit, high-risk apps) are the asking action here: [asks] on.
pytestmark = [pytest.mark.usefixtures("no_lost_tasks"), pytest.mark.asks_on]
CANARY = "CANARY-F092"
# F187 (ADR 0055 § 5): the model is consulted only for an action that already holds a card. cmd+q is one tap
# (always_confirm.quit) and passes the CLI profile's labels; a plain tap on e1 just runs and asks no model.
QUIT = "keys cmd+q"


def session_with(decisions: Any, spans: Any = None, out: list[str] | None = None,
                 switch: StopSwitch | None = None, tickets: Any = None) -> Session:  # fmt: skip
    route = None if decisions is None else DecisionRoute(decisions, "fake-decider")
    sink: list[str] = [] if out is None else out
    session = Session(target=NOTES, self_bundle_ids=frozenset(), emit=sink.append, clock=FakeClock(),
                      ui_language="en", stop=switch or StopSwitch(), decisions=route, timing=spans,
                      tickets=tickets)  # fmt: skip
    session.printed = sink  # type: ignore[attr-defined]
    return session


def test_the_session_puts_its_checks_on_the_gate_context() -> None:
    routed = session_with(answering("no_risk"))
    assert routed.ctx.checks is routed.checks and routed.checks.routed
    offline = session_with(None)
    assert offline.ctx.checks is offline.checks and not offline.checks.routed
    assert offline.checks.timeout_s == 0.4 and offline.checks.gate_limit_s == STAGE_TIMEOUT_S


def test_build_checks_refuses_anything_but_a_route() -> None:
    with pytest.raises(TypeError):
        build_checks(("provider", "model"), tag="0123456789ab", clock=FakeClock(), timing=None)  # type: ignore[arg-type]


def test_each_question_gets_its_own_template_prompt_and_request() -> None:
    tag = "0123456789ab"
    for q, template in ((question(), "risk.v1"), (addressed_q(), "addressed.v1"), (step_q(), "step_done.v1"),
                        (stale_q(), "plan_stale.v1")):  # fmt: skip
        assert f"template: {template}\n" in prompt_for(q, tag).user
        request = request_factory(tag, "m")(q)
        assert request.max_output_tokens == 8 and request.images == () and request.agent == q.agent
        assert request.turn is not None
    with pytest.raises(TypeError):
        prompt_for(object(), tag)


@pytest.mark.asyncio
async def test_a_turn_asks_the_decisions_model_and_shows_model_ask() -> None:
    spans = Spans()
    provider = answering("ask")
    run = await turn(lines(QUIT), session=session_with(provider, spans), spans=spans)
    assert run.code == 0, run.text()
    [event] = [e for e in run.events if e["event"] == "planned"]
    assert MODEL_ASK in event["rule_ids"] and provider.calls == 1
    assert [s["outcome"] for s in spans.rows if s["span"] == "decision"] == ["ask"]
    assert run.link.types() == ["observe"]  # Rehearsal: no act


@pytest.mark.asyncio
async def test_without_a_decisions_route_the_turn_is_as_before() -> None:
    before = await turn(lines("tap e1", 'say "hi"'))
    after = await turn(lines("tap e1", 'say "hi"'), session=session_with(None))
    strip = [
        {k: v for k, v in e.items() if k not in ("decision_id", "action_id", "turn")} for e in before.events
    ]
    again = [
        {k: v for k, v in e.items() if k not in ("decision_id", "action_id", "turn")} for e in after.events
    ]
    assert strip == again and before.humans() == after.humans()


@pytest.mark.asyncio
async def test_one_decision_span_per_non_exempt_action_and_no_content() -> None:
    spans = Spans()
    session = session_with(answering("no_risk"), spans)
    run = await turn(lines(QUIT, f'say "{CANARY}"', "tap e1"), session=session, spans=spans,
                     task=f"{CANARY} task")  # fmt: skip
    assert run.code == 0, run.text()
    # F187: one span for the one-tap quit; the exempt say and the just-runs tap ask no model
    assert [s["outcome"] for s in spans.rows if s["span"] == "decision"] == ["no_risk"]
    assert CANARY not in repr(spans.rows)
    provider = session.checks.decider._provider  # type: ignore[union-attr]
    assert all(CANARY not in r.prompt for r in provider.requests)  # the task never reaches a decision


# --- stop paths (Rev 2 item 3) -------------------------------------------------------------------------


def live_with(checks: DecisionChecks, spy: Any, switch: StopSwitch, out: list[str]) -> Session:
    session = session_with(None, out=out, switch=switch, tickets=spy)
    session.ctx = dataclasses.replace(session.ctx, mode=Mode.LIVE, checks=checks)
    session._dispatcher._armed = lambda: True
    session._dispatcher._arm_id = lambda: "msg_testarm00001"  # F049
    assert session.claim_target() is None
    session.begin_turn(TABLE, frozenset({"e1", "e3"}), language="en")  # F187: e3 "Delete" is one tap
    steady(session, TABLE)  # F051: the step observe before each Live act sees the same screen
    return session


def fake_checks(timer: FakeTimer, decider: Any) -> DecisionChecks:
    return DecisionChecks(decider=decider, clock=timer.clock, timing=DecideSpans(),
                          gate_limit_s=STAGE_TIMEOUT_S, sleep=timer.sleep)  # fmt: skip


def spy_outcomes(session: Session) -> list[Any]:
    seen: list[Any] = []
    real = session.gate.decide

    async def decide(act: Any, ctx: Any) -> GateDecision:
        try:
            decision = await real(act, ctx)
        except BaseException as err:
            seen.append(type(err))
            raise
        seen.append(decision)
        return decision

    session.gate.decide = decide  # type: ignore[method-assign]
    return seen


async def _settle(n: int = 60) -> None:
    for _ in range(n):
        await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_a_stop_cancels_the_tracked_turn_during_the_check() -> None:
    """(a) The switch cancels the tracked task: CancelledError, stream closed, no decision, no ticket."""
    timer, switch, out, spy = FakeTimer(), StopSwitch(), [], issuer()
    provider = CountingProvider([Stall()])
    model = build_checks(DecisionRoute(provider, "m"), tag="0123456789ab", clock=timer.clock, timing=None)
    session = live_with(fake_checks(timer, model.decider), spy, switch, out)
    seen = spy_outcomes(session)
    task = asyncio.ensure_future(session.submit(action(Verb.TAP, "e3", app=LIVE_NOTES)))  # F187
    switch.track(session.agent.id, task)
    await _settle()
    assert provider.calls == 1 and not task.done()
    switch.stop("button")
    with pytest.raises(asyncio.CancelledError):
        await task
    assert seen == [asyncio.CancelledError] and spy.calls == 0 and provider.closed
    assert not any(r["event"] == "ready" for r in records(out))


@pytest.mark.parametrize("answer", ["hang", "no_risk"])
@pytest.mark.asyncio
async def test_a_halt_alone_lets_the_check_end_then_refuses_at_the_post_decide_check(answer: str) -> None:
    """(b) Halt, no task cancel: the check ends by its 400 ms (or answers), then deny.stopped, no ticket."""
    timer, switch, out, spy = FakeTimer(), StopSwitch(), [], issuer()
    decider = FakeDecider([Reply("no_risk", delay_s=0.2)], sleep=timer.sleep) if answer == "no_risk" else None
    if decider is None:
        model = build_checks(DecisionRoute(CountingProvider([Stall()]), "m"), tag="0123456789ab",
                             clock=timer.clock, timing=None)  # fmt: skip
        decider = model.decider
    session = live_with(fake_checks(timer, decider), spy, switch, out)
    task = asyncio.ensure_future(session.submit(action(Verb.TAP, "e3", app=LIVE_NOTES)))  # F187
    await _settle()
    session.halt()
    timer.advance(0.399 if answer == "hang" else 0.2)
    await _settle()
    if answer == "hang":
        assert not task.done()
        timer.advance(0.001)
    result = await asyncio.wait_for(task, 2)
    assert result.event == "denied" and result.act is None and spy.calls == 0
    assert records(out)[-1]["rule_ids"][0] == STOPPED


# --- S-14 disclosure ------------------------------------------------------------------------------------


def test_the_disclosure_names_what_decision_checks_send_only_for_a_leaving_host() -> None:
    plain = run_text.disclosure("planner: cloud", ("api.anthropic.com",))
    with_decisions = run_text.disclosure("planner: cloud", ("api.anthropic.com",), "api.openai.com")
    assert plain == ("models: planner: cloud. Sent to api.anthropic.com: your task text and the app's "
                     "element text (labels and values; no screenshots).")  # fmt: skip
    assert with_decisions == plain + DECISIONS_SENTENCE.format(host="api.openai.com")


# Security review LOW 2: every field the risk summary carries is disclosed (label, near, typed text, combo,
# menu item, scroll direction, launch arg).
DECISIONS_SENTENCE = (
    " Decision checks send {host}, for each action: the app, the target's label (and nearby text when the "
    "control has none), and what the action does: up to 120 characters of typed text, a key combo, a menu "
    "item, a scroll direction or an app to launch (also in Rehearsal)."
)


def test_text_constants_unchanged_for_stop() -> None:
    assert run_text.EXIT_STOPPED == 15


def test_fake_text_step_is_a_plain_answer() -> None:
    assert isinstance(answering("x").script[0], Text)


# --- the decisions route from routing.toml ---------------------------------------------------------------


def _load(tmp: Any, monkeypatch: pytest.MonkeyPatch, config: str) -> Any:
    from hc.session.planner_route import PlannerRoute, load_planner
    from unit.providers.routing_helpers import FAKE_KEY, write

    for env in ("HC_ANTHROPIC_KEY", "HC_OPENAI_WORK", "HC_GEMINI_KEY", "HC_OPENAI_KEY"):
        monkeypatch.setenv(env, FAKE_KEY)
    (tmp / "cfg").mkdir(mode=0o700, parents=True, exist_ok=True)
    got = load_planner(FakeClock(), routing_path=write(tmp / "cfg", config))
    assert isinstance(got, PlannerRoute), got
    asyncio.run(got.aclose())
    return got


def test_a_local_decisions_route_is_carried_without_a_decisions_disclosure(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unit.providers.routing_helpers import CLOUD_PLANNER_LOCAL_DECISIONS

    got = _load(tmp_path, monkeypatch, CLOUD_PLANNER_LOCAL_DECISIONS)
    assert type(got.decisions) is DecisionRoute and got.decisions.model == "llama3.2:3b"
    assert got.disclosure is not None and "Decision checks" not in got.disclosure


def test_a_cloud_decisions_route_is_disclosed(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from unit.providers.routing_helpers import ALL_CLOUD_CUSTOM

    got = _load(tmp_path, monkeypatch, ALL_CLOUD_CUSTOM)
    assert got.decisions is not None and got.decisions.model == "fake-gemini-model"
    assert "Decision checks send generativelanguage.googleapis.com" in got.disclosure
    assert got.disclosure.endswith(DECISIONS_SENTENCE.format(host="generativelanguage.googleapis.com"))


def test_no_decisions_job_means_heuristics_only(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from unit.providers.routing_helpers import LOCAL_PLANNER_ONLY

    assert _load(tmp_path, monkeypatch, LOCAL_PLANNER_ONLY).decisions is None


@pytest.mark.asyncio
async def test_decision_checks_never_produce_an_act() -> None:
    """Every check, every answer, ten times: zero tickets. A submit afterwards gets exactly its one ticket."""
    out: list[str] = []
    spy = issuer()
    for answer in (
        "yes",
        "no",
        "unsure",
        "done",
        "not_done",
        "fresh",
        "stale",
        "no_risk",
        "ask",
        "deny",
        "?",
    ):
        timer = FakeTimer()
        provider = answering(answer)
        model = build_checks(DecisionRoute(provider, "m"), tag="0123456789ab", clock=timer.clock, timing=None)
        session = live_with(fake_checks(timer, model.decider), spy, StopSwitch(), out)
        live_checks = session.ctx.checks
        assert live_checks is not None and live_checks.routed
        for _ in range(10):
            await live_checks.addressed(addressed_q())
            await live_checks.step_done(step_q())
            await live_checks.plan_stale(stale_q())
            await live_checks.risky(question())
        assert (
            provider.calls == 40 and spy.calls == 0 and not any(r["event"] == "ready" for r in records(out))
        )
        session.release_target()
    timer = FakeTimer()
    model = build_checks(DecisionRoute(answering("no_risk"), "m"), tag="0123456789ab", clock=timer.clock,
                         timing=None)  # fmt: skip
    session = live_with(fake_checks(timer, model.decider), spy, StopSwitch(), out)
    done = await session.submit(action(Verb.TAP, "e1", app=LIVE_NOTES))
    assert done.event == "ready" and done.act is not None and spy.calls == 1


# --- security review LOW 1: the shown view can't change under an awaited stage -----------------------------


class SwappingDecider:
    """A decider that, while the gate awaits it, reloads the session's view so e1 reads "Send", then says
    no_risk. The gate must notice the view changed under the await and deny."""

    def __init__(self, session: Session) -> None:
        self.session = session

    async def decide(self, question: Any) -> str:
        from hc.observe.table import ElementTable, Row

        rows = tuple(dataclasses.replace(r, label="Send") if r.ref == "e1" else r for r in TABLE.rows)
        swapped: ElementTable = dataclasses.replace(TABLE, rows=rows)
        assert isinstance(swapped.rows[0], Row)
        self.session.resolver.load(swapped, frozenset({"e1"}))
        return "no_risk"


@pytest.mark.asyncio
async def test_a_view_swapped_during_the_decision_await_is_denied_without_a_ticket() -> None:
    from hc.safety.gate import VIEW_CHANGED

    out: list[str] = []
    spy = issuer()
    timer = FakeTimer()
    session = live_with(fake_checks(timer, None), spy, StopSwitch(), out)
    session.ctx = dataclasses.replace(session.ctx, checks=fake_checks(timer, SwappingDecider(session)))
    done = await session.submit(action(Verb.TAP, "e3", app=LIVE_NOTES))  # F187: a one-tap action
    assert done.event == "denied" and done.act is None and spy.calls == 0
    assert done.decision is not None and VIEW_CHANGED in done.decision.rule_ids
    assert done.decision.rule_ids[0] == VIEW_CHANGED


@pytest.mark.asyncio
async def test_an_unchanged_view_across_the_await_is_still_ready() -> None:
    out: list[str] = []
    spy = issuer()
    timer = FakeTimer()
    session = live_with(fake_checks(timer, FakeDecider(["no_risk"])), spy, StopSwitch(), out)
    done = await session.submit(action(Verb.TAP, "e1", app=LIVE_NOTES))
    assert done.event == "ready" and spy.calls == 1
