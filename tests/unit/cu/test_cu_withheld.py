"""Pre-launch seam review HIGH 1 (plan.md § 9): spoken card numbers, one-time codes and passwords never reach
a model: not the early opening on a partial, the early clause, the loop's opening, follow-ups, the fast pick,
the vision point or any text-model request; and nothing in a log."""

import asyncio
import logging
from contextlib import aclosing
from typing import Any

import pytest

from hc.act.dispatcher import Dispatched
from hc.core import withheld
from hc.core.clock import FakeClock
from hc.core.ids import AgentId, TurnId
from hc.core.redact import scrub_text
from hc.core.refs import AppRef
from hc.cu import calls
from hc.cu.client import CuClient
from hc.cu.prewarm import Prewarm
from hc.engine import pick, vision
from hc.engine.opening import Lead
from hc.providers.base import ProviderRequest
from hc.providers.computer_use import CuContent, CuResult
from hc.providers.fake import FakeProvider, Text
from hc.providers.run import stream_turn
from hc.safety.gate import GateDecision, Mode, Outcome
from hc.session.early_plan import EarlyPlan
from hc.session.follow_ups import FollowUps
from unit.cu.cu_support import CuRun, FakeCu, FakeStreamCu, call, play, rig
from unit.safety.ticket_support import AGENT, NOTES

CARD = "4111 1111 1111 1111"
SECRETS = ("4111", "1111 1111", "482917", "hunter2")
TAG = "a1b2c3d4e5f6a7b8"


def clean(text: str | None) -> bool:
    return not any(s in (text or "") for s in SECRETS)


def client(run: CuRun) -> CuClient:
    return CuClient(run.link.send, run.link.inbox.cu, str(run.session.agent.id), FakeClock(), lambda: False)


def every_text(provider: FakeCu) -> list[str]:
    out: list[str] = []
    for c in provider.sent:
        out += [c.text or "", *(r.text or "" for r in c.results)]
    return out


@pytest.mark.asyncio
async def test_a_partial_with_a_card_number_starts_no_early_opening() -> None:
    provider = FakeCu("never")
    run = rig(provider)
    prewarm = Prewarm()
    assert not prewarm.begin(f"pay with my card {CARD}", provider, client(run))
    await asyncio.sleep(0.01)
    assert provider.sent == [] and run.link.screens == 0  # no screenshot, no model call


@pytest.mark.asyncio
async def test_a_secret_in_a_later_partial_drops_the_running_opening() -> None:
    provider = FakeCu("early")
    run = rig(provider)
    prewarm = Prewarm()
    assert prewarm.begin("log in to my bank", provider, client(run))
    assert not prewarm.begin("log in to my bank, password is hunter2", provider, client(run))
    assert prewarm._slot is None


@pytest.mark.asyncio
async def test_an_early_clause_never_starts_on_a_secret() -> None:
    provider = FakeCu("never")
    run = rig(provider)
    prewarm = Prewarm()
    got = Lead(clause="open code 482917", name="code 482917", closed=True, rest="", site=None)
    assert not prewarm.begin_clause(got, provider, client(run), act=object())
    plan = EarlyPlan(FakeClock(), lambda: False, later=lambda delay, cb: pytest.fail("no timer"))
    plan.bind(run.link.send, run.link.inbox, act=object())
    plan.heard(False, "open gmail and enter code 482917")  # the head clause is clean, the partial is not
    assert plan._clause is None and plan._clause_timer is None
    await asyncio.sleep(0.01)
    assert provider.sent == []


@pytest.mark.asyncio
async def test_the_tree_skips_the_prewarm_on_a_secret_partial() -> None:
    provider = FakeCu("never")
    run = rig(provider)
    plan = EarlyPlan(FakeClock(), lambda: False)

    class Route:
        acting, cu = "vision", provider

    plan.bind(run.link.send, run.link.inbox)
    plan.heard(False, "the verification code is 482917")
    assert not plan.warmed(Route())
    plan.stable("the verification code is 482917")
    await asyncio.sleep(0.01)
    assert provider.sent == [] and plan.starts == 0


@pytest.mark.asyncio
async def test_a_final_with_a_secret_never_claims_an_early_opening() -> None:
    provider = FakeCu("early", "Done.")
    run = rig(provider)
    prewarm = Prewarm()
    prewarm.begin("pay with my card", provider, client(run))
    await asyncio.sleep(0.01)
    await play(run, f"pay with my card {CARD}", prewarm=prewarm)
    assert prewarm.hits == 0
    assert all(clean(t) for t in every_text(provider))


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
async def test_the_loop_opening_carries_the_withheld_words_and_the_note(stream: bool) -> None:
    provider = FakeStreamCu("I can't type that.") if stream else FakeCu("I can't type that.")
    run = await play(rig(provider), "sign in to the bank, my password is hunter2")
    first = provider.sent[0].text or ""
    assert clean(first)
    assert withheld.PASSWORD in first and withheld.NOTE in first and run.code == 0


@pytest.mark.asyncio
async def test_follow_ups_are_withheld_too() -> None:
    queue = FollowUps()

    class SaysMore(FakeCu):
        async def step(self, history: Any, content: Any) -> Any:
            got = await super().step(history, content)
            if len(self.sent) == 1:
                assert queue.add("tsk_follow0000000001", "the code is 482917")
            return got

    provider = SaysMore((call("left_click", coordinate=[5, 5]),), "Done.")
    await play(rig(provider), "open the login page", follow_ups=queue)
    assert len(provider.sent) == 2
    assert all(clean(t) for t in every_text(provider))
    assert withheld.CODE in (provider.sent[1].text or "")


def test_withhold_covers_every_text_of_a_turn() -> None:
    from hc.cu.prompt import withhold

    content = CuContent(results=(CuResult("t1", "computer", text=f"typed {CARD}"),), text="my code is 482917")
    got = withhold(content)
    assert clean(got.text) and clean(got.results[0].text)
    same = CuContent(text="click Continue")
    assert withhold(same) is same


class Spy(FakeProvider):
    def __init__(self, reply: str = "ok") -> None:
        super().__init__([Text(reply)])
        self.requests: list[ProviderRequest] = []

    def stream(self, request: ProviderRequest) -> Any:
        self.requests.append(request)
        return super().stream(request)


class _Spans:
    def span(self, **_: object) -> None:
        return None


def _request(prompt: str) -> ProviderRequest:
    return ProviderRequest(agent=AgentId("agt_cli"), turn=TurnId("trn_1"),
                           app=AppRef(bundle_id="com.apple.Notes", pid=None, name="Notes"),
                           model="fake-model", system="s", prompt=prompt, max_output_tokens=8)  # fmt: skip


@pytest.mark.asyncio
async def test_every_text_model_request_is_withheld() -> None:
    spy = Spy()
    chunks = stream_turn(spy, _request(f"Task: type {CARD} then the code 482917"), timing=_Spans(),
                         clock=FakeClock(), first_chunk_timeout_s=1, idle_timeout_s=1)  # fmt: skip
    async with aclosing(chunks):
        assert [c.text async for c in chunks] == ["ok"]
    assert clean(spy.requests[0].prompt) and withheld.CARD in spy.requests[0].prompt


@pytest.mark.asyncio
async def test_the_fast_pick_gets_the_withheld_words() -> None:
    spy = Spy('{"action": "none", "targetId": null, "confidence": 0, "needsUser": true}')

    class Reader:
        provider, model, clock = spy, "fake-model", FakeClock()

    cands = [pick.Candidate(1, "AXButton", "Continue", "page", "top left")]
    await pick.ask(Reader(), "my pin is 482917", cands, agent=AgentId("agt_cli"), tag=TAG, app="Browser",
                   title="Bank", recent=("password is hunter2",))  # fmt: skip
    assert spy.requests and clean(spy.requests[0].prompt)
    _, user = pick.prompt(f"pay {CARD}", cands, tag=TAG, app="Browser", title=None)
    assert clean(user)


def test_the_vision_point_gets_the_withheld_words() -> None:
    _, user = vision.prompt(f"press pay for card {CARD}", "pay", tag=TAG, width=10, height=10)
    assert clean(user) and withheld.CARD in user


@pytest.mark.parametrize("rule", ["deny.credential", "deny.payment_step"])
def test_a_typed_secret_denial_tells_the_user_to_enter_it(rule: str) -> None:
    from hc.core.action import Action, Verb
    from hc.core.ids import ActionId
    from unit.safety.ticket_support import TURN

    action = Action(id=ActionId.new(), agent=AGENT, app=NOTES, verb=Verb.TAP, target="e1", turn=TURN,
                    line_no=1)  # fmt: skip
    decision = GateDecision("dec_1", action.id, AGENT, NOTES, Mode.LIVE, Outcome.DENY, None, (rule,), (), 0.0)
    assert calls._denied(Dispatched(decision=decision, event="denied")) == withheld.REFUSAL


@pytest.mark.asyncio
async def test_nothing_reaches_a_log(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    provider = FakeCu("I can't type that.")
    run = await play(rig(provider), f"pay with {CARD}, code 482917, password is hunter2")
    logged = "\n".join([caplog.text, *run.printed, *run.out, *run.err])
    assert clean(logged)
    assert clean(scrub_text(f"heard: pay with {CARD} and password is hunter2"))
