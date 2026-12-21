"""F194 in Rehearsal (contract § 3.1 rows 6 and 8, § 3.2 rows 5-7; Rev 1 items 2 and 6): a stale-focus keys
Return or shortcut makes exactly one read-only step observe and is judged on its focus; nothing else looks
again, nothing is sent, and a missing answer is judged as today (once per turn)."""

import time
from typing import Any

import pytest

from hc.core.action import Verb
from hc.core.refs import AppRef
from hc.session.session import CLI_RUN_PROFILE
from unit.session.keys_focus_support import CHROME, LABELS_OFF, Rig, pins, rules, screen
from unit.session.run_support import FakeLink, Turn, lines, new_session, observation, turn

APP = {"bundle_id": CHROME.bundle_id, "name": CHROME.name, "pid": CHROME.pid}
TARGET = AppRef(bundle_id=CHROME.bundle_id, pid=None, name=CHROME.name)
TODAY = ("deny.secure_field", "label.sends", "always_confirm.send", "name_floor.unknown")  # the live bug's
# (seen with Sends off, the pre-F188 run profile; the row pins LABELS_OFF)


def chrome(elements: list[dict[str, Any]]) -> Any:
    return observation(elements=elements, app=APP)


async def play(script: list[str], step: Any, *, link: FakeLink | None = None, labels: Any = None) -> Turn:
    session = new_session(target=TARGET)
    if labels is not None:
        from dataclasses import replace

        session.ctx = replace(session.ctx, labels=labels)
    link = link or FakeLink(chrome(screen()), step_reply=step if step is None else chrome(step))
    return await turn(lines(*script), session=session, link=link)


def keys_events(run: Turn) -> list[dict[str, Any]]:
    return [e for e in run.events if e.get("verb") == "keys"]


def level(event: dict[str, Any]) -> tuple[str, str | None, tuple[str, ...]]:
    return event["event"], event.get("would") or event.get("outcome"), tuple(event["rule_ids"])


PUT_RETURN = ["tap e3", 'put e3 "flights to goa" replace', "keys return"]


@pytest.mark.asyncio
async def test_rehearsal_return_after_a_put_is_judged_on_one_step_observe(monkeypatch: Any) -> None:
    pins(monkeypatch)
    run = await play(PUT_RETURN, screen(bar_focus=True, value="flights to goa", focus="bar"))
    assert run.code == 0, run.text()
    (ret,) = keys_events(run)
    assert level(ret) == ("planned", "allow", ())
    assert len(run.link.step_observes()) == 1
    assert run.link.types().count("observe") == 2 and "act" not in run.link.types()
    spans = [r for r in run.spans.rows if r["span"] == "observe" and r.get("action") is not None]
    assert [(str(r["action"]), r["outcome"]) for r in spans] == [(ret["action_id"], "ok")]  # D8


@pytest.mark.asyncio
async def test_not_stale_makes_no_extra_observe(monkeypatch: Any) -> None:
    pins(monkeypatch)
    run = await play(["keys return"], screen(bar_focus=True, value="goa", focus="bar"))
    assert run.link.step_observes() == []


@pytest.mark.asyncio
async def test_two_stale_keys_make_one_observe_each() -> None:
    run = await play(["tap e5", "keys cmd+l", "keys cmd+t"], screen(focus="plain"))
    assert len(run.link.step_observes()) == 2
    assert [level(e)[:2] for e in keys_events(run)] == [("planned", "allow"), ("planned", "allow")]


@pytest.mark.asyncio
async def test_rehearsal_observe_no_answer_is_judged_as_today(monkeypatch: Any) -> None:
    pins(monkeypatch)
    run = await play(PUT_RETURN, None, labels=LABELS_OFF)
    assert run.code == 0, run.text()
    (ret,) = keys_events(run)
    assert level(ret) == ("denied", "deny", TODAY)
    assert len(run.link.step_observes()) == 1


@pytest.mark.asyncio
async def test_two_stale_returns_no_reply_one_observe() -> None:
    run = await play(["tap e5", "keys return", "keys return"], None)
    assert len(run.link.step_observes()) == 1  # the second Return makes none (Rev 1 item 6)
    assert [level(e)[0] for e in keys_events(run)] == ["denied", "denied"]


@pytest.mark.timing  # one reply wait at most (FakeLink never answers a step observe)
@pytest.mark.asyncio
async def test_two_stale_returns_no_reply_wait_once() -> None:
    start = time.monotonic()
    await play(["tap e5", "keys return", "keys return"], None)
    assert time.monotonic() - start < 2 * (0.25 + 0.2)  # less than two waits for an answer (budget + grace)


@pytest.mark.asyncio
async def test_tap_put_turn_makes_no_step_observe() -> None:
    run = await play(["tap e3", 'put e3 "x" replace', "tap e5"], screen(focus="plain"))
    assert run.link.step_observes() == []


@pytest.mark.asyncio
async def test_stale_typing_key_is_never_rebound() -> None:
    run = await play(["tap e5", "keys a", "keys space", "keys delete"], screen(bar_focus=True, focus="bar"))
    assert run.link.step_observes() == []
    assert all(level(e)[0] == "denied" and e["rule_ids"][0] == "deny.secure_field" for e in keys_events(run))


@pytest.mark.asyncio
async def test_rehearsal_shortcut_after_a_tap() -> None:
    run = await play(["tap e5", "keys cmd+l"], screen(focus="plain"))
    (shortcut,) = keys_events(run)
    assert level(shortcut) == ("planned", "allow", ())


class StopLink(FakeLink):
    """Presses stop while answering the first step observe."""

    session: Any = None

    async def send(self, message: Any) -> None:
        if getattr(message, "type", None) == "observe" and message.body.step is True:
            self.session.stop_switch.stop("gesture")
        await super().send(message)


@pytest.mark.asyncio
async def test_stop_during_the_focus_observe(monkeypatch: Any) -> None:
    pins(monkeypatch)
    session = new_session(target=TARGET)
    decided: list[Any] = []
    real = session.gate.decide

    async def decide(act: Any, ctx: Any) -> Any:
        decided.append(act.verb)
        return await real(act, ctx)

    session.gate.decide = decide  # type: ignore[method-assign]
    link = StopLink(chrome(screen()), step_reply=chrome(screen(bar_focus=True, value="goa", focus="bar")))
    link.session = session
    await turn(lines(*PUT_RETURN), session=session, link=link)
    assert Verb.KEYS not in decided  # stopped: no gate decision for the Return
    assert any("deny.stopped" in line for line in session.printed)  # type: ignore[attr-defined]


SCREENS = {
    "address-bar": screen(bar_focus=True, value="flights to goa", focus="bar"),
    "post-button": screen(focus="post"),
    "no-focus": screen(focus="none"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(SCREENS))
@pytest.mark.parametrize("labels", [CLI_RUN_PROFILE], ids=["run-profile"])
async def test_rehearsal_and_live_agree(monkeypatch: Any, name: str, labels: Any) -> None:
    pins(monkeypatch)
    run = await play(['put e3 "flights to goa" at end', "keys return"], SCREENS[name], labels=labels)
    (ret,) = keys_events(run)
    rig = Rig(lambda i: SCREENS[name], labels=labels)
    await rig.submit(Verb.PUT, "e3", text="flights to goa", at="end")
    _, live = await rig.submit(Verb.KEYS, combo="return")
    assert live.decision is not None
    assert (ret.get("would") or "deny", tuple(ret["rule_ids"])) == (live.decision.outcome.value, rules(live))
