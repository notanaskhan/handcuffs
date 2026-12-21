"""F153 T2c, T2d, T4a (unit level), T6a: the app pop-up on the real card wiring (docs/sprints/F153.md § 3).

Wired Live turns on the F183 action-path rig (real Gate, ConfirmQueue, `run_once` → `LiveConfirm.resolve` →
`Session.submit_confirmed`), with the rig's terminal prompter replaced by the pop-up's AppPrompter and the app
played by `confirm_view` / `confirm_reply` messages. The rig's session has no act sender, so a confirmed act
ends `ready` (its ticket and act are built and recorded by the spies)."""

import asyncio
from typing import Any

import pytest

from guardrails.action_path_drivers import CONFIRMED, Case
from hc.app.confirm_tier import pop_up_tier
from hc.app.prompter import ARM_S, AppPrompter, new_card_id
from hc.safety.tiers import Tier
from hc.session.confirm import COUNTDOWN_S, TIMEOUT_S, ConfirmQueue
from hc.session.live_confirm import LiveConfirm, NullHold, must_only
from unit.app.confirm_support import TASK, Lines, reply, view
from unit.session.live_confirm_support import Rec, readies
from unit.session.run_support import Turn
from unit.session.support import settle

pytestmark = pytest.mark.asyncio


class PopUp(Rec):
    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, script: tuple[str, ...], *, tier: Any = pop_up_tier
    ) -> None:
        super().__init__(monkeypatch, Case("pop-up", script, 1, wired=True))
        self.lines = Lines()
        self.ends: list[str] = []
        self.prompter = AppPrompter(send=self.lines, clock=self.r.clock, task=TASK,
                                    stopped=self.r.session.stop_switch.is_stopped,
                                    err=lambda _: None)  # fmt: skip
        self.r.queue = ConfirmQueue(self.prompter, clock=self.r.clock)
        self.confirm = LiveConfirm(self.r.queue, self.r.session, armed=self.r.session._dispatcher.armed_now,
                                   out=NullHold(), clock=self.r.clock, timing=self.spans, tier=tier,
                                   on_end=self.ends.append)  # fmt: skip
        self.r.session.stop_switch.register_queue(self.r.queue, lambda _: None)

    async def card(self) -> dict[str, Any]:
        for _ in range(200):
            if self.lines.shows():
                return self.lines.shows()[-1]
            await asyncio.sleep(0)
        raise AssertionError("no confirm_show")

    async def shown(self) -> str:
        card: str = (await self.card())["card"]
        self.prompter.on_view(view(card))
        await settle()
        return card

    async def answer(self, answer: str, *, after: float = ARM_S, card: str | None = None) -> None:
        shown = await self.shown()
        self.r.clock.advance(after)
        self.prompter.on_reply(
            reply(card or shown, answer, action_id=self.action_id(), decision_id=self.decision())
        )
        await settle()

    def action_id(self) -> str:
        body: dict[str, Any] = self.lines.shows()[-1]
        return str(body["action_id"])

    def decision(self) -> str:
        return str(self.lines.shows()[-1]["decision_id"])

    def confirmed(self) -> int:
        return sum(1 for entry, _, done in self.r.log.submits if entry == CONFIRMED and done.event == "ready")


async def run(rec: PopUp, during: Any) -> Turn:
    task = rec.task(*rec.r.case.script)
    await rec.card()
    await during(rec)
    return await asyncio.wait_for(task, 5)


async def test_yes_on_the_pop_up_sends_exactly_one_confirmed_act(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = PopUp(monkeypatch, ("tap e5",))

    async def yes(r: PopUp) -> None:
        await r.answer("yes")

    await run(rec, yes)
    assert rec.confirmed() == 1 and len(readies(rec.r)) == 1 and len(rec.r.log.grants) == 1
    show = rec.lines.shows()[0]
    assert show["tier"] == "must" and show["action"] == "tap e5"
    assert show["why"][0]["rule_id"].startswith(("always_confirm.send", "name_floor.send"))
    assert rec.lines.closes()[0]["reason"] == "approved" and rec.ends == ["yes"]


@pytest.mark.parametrize(("answer", "end"), [("no", "no"), ("cancel", "no"), ("expired", "timeout")])
async def test_no_cancel_and_the_apps_expiry_send_nothing(monkeypatch: pytest.MonkeyPatch, answer: str,
                                                          end: str) -> None:  # fmt: skip
    rec = PopUp(monkeypatch, ("tap e5", "tap e8"))

    async def say(r: PopUp) -> None:
        await r.answer(answer, after=1.0)

    turn = await run(rec, say)
    assert rec.confirmed() == 0 and readies(rec.r) == [] and rec.ends == [end]
    assert [a.target for _, a, _ in rec.r.log.submits] == ["e5"]  # the rest of the turn is not gated
    # F067 security review (MEDIUM, LOW): e5 is a Send card (one-tap) and an expiry is a timeout, so the
    # pop-up's No / Cancel / expiry pauses the task (exit 11) instead of re-planning; nothing was re-asked.
    assert turn.code == 11 and len(rec.lines.shows()) == 1
    assert not any("planning the rest again" in line for line in turn.err)
    assert sum("was not approved; paused" in line for line in turn.err) == 1


async def test_thirty_seconds_of_silence_send_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = PopUp(monkeypatch, ("tap e5",))

    async def silence(r: PopUp) -> None:
        await r.shown()
        r.r.clock.advance(TIMEOUT_S)
        await settle()

    await run(rec, silence)
    assert rec.confirmed() == 0 and rec.ends == ["timeout"] and rec.lines.closes()[0]["reason"] == "timeout"


async def test_a_reply_for_another_card_sends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = PopUp(monkeypatch, ("tap e5",))

    async def wrong(r: PopUp) -> None:
        await r.answer("yes", card=new_card_id())

    await run(rec, wrong)
    assert rec.confirmed() == 0 and rec.ends == ["cancelled"]


async def test_stop_while_the_card_is_up_closes_it_as_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = PopUp(monkeypatch, ("tap e5",))

    async def stop(r: PopUp) -> None:
        await r.shown()
        r.r.session.stop_switch.stop("gesture")
        await settle()

    await run(rec, stop)
    assert rec.confirmed() == 0 and rec.lines.closes() == [{"card": rec.lines.card(), "reason": "stopped"}]


# --- heads-up only on the pop-up (T2d, T6a) ---------------------------------------------------------------


async def test_a_heads_up_counts_down_on_the_pop_up_and_goes_ahead_while_visible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rec = PopUp(monkeypatch, ("tap e10",))

    async def silence(r: PopUp) -> None:
        await r.shown()
        r.r.clock.advance(COUNTDOWN_S)
        await settle()

    await run(rec, silence)
    assert rec.lines.shows()[0]["tier"] == "heads_up" and rec.lines.shows()[0]["limit_ms"] == 3000
    assert rec.confirmed() == 1 and rec.lines.closes()[0]["reason"] == "expiry"


async def test_a_heads_up_hidden_during_the_countdown_sends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = PopUp(monkeypatch, ("tap e10",))

    async def hide(r: PopUp) -> None:
        card = await r.shown()
        r.r.clock.advance(1.0)
        r.prompter.on_view(view(card, "hidden"))
        r.prompter.on_view(view(card))
        r.r.clock.advance(COUNTDOWN_S)
        await settle()

    await run(rec, hide)
    assert rec.confirmed() == 0


async def test_the_terminal_policy_shows_a_heads_up_as_must(monkeypatch: pytest.MonkeyPatch) -> None:
    """T6a: `must_only` (the `hc run` default) never counts down, even on this surface; silence cancels."""
    rec = PopUp(monkeypatch, ("tap e10",), tier=must_only)

    async def silence(r: PopUp) -> None:
        await r.shown()
        r.r.clock.advance(COUNTDOWN_S + 1.0)
        await settle()
        assert not r.lines.closes()  # a must card is still up after the countdown would have run out
        r.r.clock.advance(TIMEOUT_S)
        await settle()

    await run(rec, silence)
    assert rec.lines.shows()[0]["tier"] == "must" and rec.confirmed() == 0


async def test_the_policies() -> None:
    assert must_only(None) is Tier.MUST  # type: ignore[arg-type]
    assert pop_up_tier(None) is Tier.MUST  # type: ignore[arg-type]  # not a heads-up decision: must


async def test_card_text_reaches_only_the_card_never_a_log(monkeypatch: pytest.MonkeyPatch) -> None:  # S-14
    """The canary rides in the target label and the typed text; it crosses only inside `confirm_show`."""
    from unit.app.confirm_support import put_request
    from unit.session.support import FakeAsyncClock

    errors: list[str] = []
    lines = Lines()
    clock = FakeAsyncClock()
    prompter = AppPrompter(send=lines, clock=clock, task=TASK, stopped=lambda: False, err=errors.append)
    queue = ConfirmQueue(prompter, clock=clock)
    task = asyncio.create_task(queue.submit(put_request(text="CANARY-153 text", label="CANARY-153 label")))
    await settle()
    card = lines.card()
    prompter.on_reply(reply(new_card_id()))  # an unknown card: cancels this one (r1)
    prompter.on_reply(reply(card, "no"))  # already judged (r5)
    await settle()
    await task
    prompter.on_reply(reply(card, "yes"))  # retired: the fixed line again
    shows = [line for line in lines.raw if b'"confirm_show"' in line]
    assert len(shows) == 1 and b"CANARY-153" in shows[0]
    assert all(b"CANARY-153" not in line for line in lines.raw if line not in shows)
    assert errors and all("CANARY" not in e for e in errors)
