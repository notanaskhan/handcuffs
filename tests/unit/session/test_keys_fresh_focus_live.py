"""F194 in armed Live (contract § 3.1 rows 1-5, 7, 8; § 3.2): a stale-focus keys Return or shortcut is judged
on the one focused row of its own step observation, never on the put's target; anything unusual stays as
today. Through `Session.submit` / `submit_confirmed` on the keys_focus_support rig."""

from dataclasses import replace
from typing import Any

import pytest

from hc.core.action import Verb
from hc.core.ids import AgentId
from hc.core.refs import AgentRef
from hc.safety import omnibox_pins
from hc.safety.gate import Outcome
from hc.safety.search_return import OMNIBOX_RETURN, SEARCH_RETURN
from hc.session import session_steps
from unit.session.keys_focus_support import (
    ALL_ON,
    BAR,
    FIXTURE,
    LABELS_OFF,
    PLAIN,
    POST,
    SENDS_ON,
    WEB,
    Rig,
    bar,
    pins,
    plain,
    post,
    reasons,
    rules,
    screen,
    web,
)
from unit.session.run_support import element

pytestmark = pytest.mark.usefixtures("no_lost_tasks")
SENT = ("deny.", "label.", "always_confirm.")


def after_put(**kw: Any) -> Any:
    """Step observe 1 (the put's) and every later one: the given screen."""
    return lambda i: screen(**kw)


async def put_then(rig: Rig, combo: str = "return") -> Any:
    _, put = await rig.submit(Verb.PUT, "e3", text="flights to goa", at="end")
    assert put.decision is not None and put.decision.outcome is Outcome.ALLOW, rules(put)
    return await rig.submit(Verb.KEYS, combo=combo)


@pytest.mark.asyncio
async def test_return_after_a_put_in_the_address_bar_navigates_without_a_card(monkeypatch: Any) -> None:
    pins(monkeypatch)
    rig = Rig(after_put(bar_focus=True, value="flights to goa", focus="bar"))
    _, done = await put_then(rig)
    assert done.decision is not None and done.decision.outcome is Outcome.ALLOW, rules(done)
    assert not any(r.startswith(SENT) for r in rules(done))
    assert rig.kinds == [("return", OMNIBOX_RETURN)]  # placed as navigation, on the fresh focus
    assert rig.records()[-1]["event"] != "held"
    _, ret = rig.acts()
    assert ret.body.args.combo == "return"
    assert ret.body.focus_fp == BAR and ret.body.focus_fp != WEB  # the fresh focus, never the turn's


@pytest.mark.asyncio
async def test_without_the_pin_the_same_return_is_a_send(monkeypatch: Any) -> None:
    # non-vacuity: the pin is what makes it navigation; the fresh focus alone never does
    monkeypatch.setattr(omnibox_pins, "PINS", ())  # chrome-focus: production now ships Chrome's pin
    rig = Rig(after_put(bar_focus=True, value="flights to goa", focus="bar"))
    _, done = await put_then(rig)
    assert (
        done.decision is not None and done.decision.outcome is Outcome.DENY
    )  # Spends off: the default button
    assert "always_confirm.send" in rules(done) and "deny.secure_field" not in rules(done)
    asks = Rig(after_put(bar_focus=True, value="flights to goa", focus="bar"), labels=ALL_ON)
    _, held = await put_then(asks)
    assert held.decision is not None and held.decision.outcome is Outcome.CONFIRM_MUST, rules(held)


@pytest.mark.asyncio
async def test_the_same_with_a_native_search_field_is_search_return() -> None:
    def search(focused: bool, value: str = "") -> list[dict[str, Any]]:
        flags = ("enabled", "editable", "focused") if focused else ("enabled", "editable")
        field = element(
            "e3", "AXTextField", "Search", flags=flags, fp=BAR, value=value, subrole="AXSearchField"
        )
        return [
            field,
            element(
                "e10", "AXGroup", "Body", flags=("enabled",) if focused else ("enabled", "focused"), fp=WEB
            ),
        ]

    rig = Rig(lambda i: search(True, "goa"), turn=search(False), target=FIXTURE)
    _, done = await put_then(rig)
    assert done.decision is not None and done.decision.outcome is Outcome.ALLOW, rules(done)
    assert rig.kinds == [("return", SEARCH_RETURN)]
    assert rig.acts()[-1].body.focus_fp == BAR


async def first_line(labels: Any, focus: str) -> tuple[Any, tuple[str, ...]]:
    """What a fresh turn with this focus decides for a first-line Return (no stale mark at all)."""
    rig = Rig(lambda i: screen(focus=focus), turn=screen(focus=focus), labels=labels)
    _, done = await rig.submit(Verb.KEYS, combo="return")
    return done.decision.outcome, rules(done)


@pytest.mark.asyncio
@pytest.mark.parametrize("labels", [LABELS_OFF, SENDS_ON, ALL_ON], ids=["sends-off", "sends-on", "all-on"])
async def test_put_that_did_not_move_focus_judges_return_on_the_focused_button(
    monkeypatch: Any, labels: Any
) -> None:
    pins(monkeypatch)
    rig = Rig(after_put(focus="post"), labels=labels)
    _, done = await put_then(rig)
    assert done.decision is not None
    assert (done.decision.outcome, rules(done)) == await first_line(labels, "post")  # as a fresh turn would
    assert "always_confirm.send" in rules(done) and "deny.secure_field" not in rules(done)
    assert OMNIBOX_RETURN not in reasons(done) and rig.kinds == [("return", None)] and rig.bound[-1] == "Post"
    assert len(rig.acts()) == 1  # the put only: a send never runs without a Yes
    if labels is LABELS_OFF:
        assert "label.sends" in rules(done)
    if labels is ALL_ON:
        assert done.decision.outcome is Outcome.CONFIRM_MUST


@pytest.mark.asyncio
async def test_put_then_no_focus_is_secure_unknown(monkeypatch: Any) -> None:
    pins(monkeypatch)
    rig = Rig(after_put(focus="none"))
    _, done = await put_then(rig)
    assert done.decision is not None and done.decision.outcome is Outcome.DENY
    assert rules(done)[0] == "deny.secure_field" and "secure-unknown" in reasons(done)
    assert len(rig.acts()) == 1


@pytest.mark.asyncio
async def test_put_target_is_never_adopted(monkeypatch: Any) -> None:
    pins(monkeypatch)
    rig = Rig(after_put(focus="post"))
    seen: list[Any] = []
    real = rig.session.resolver.rebind_keys_focus

    def spy(act: Any, row: Any, **kw: Any) -> None:
        real(act, row, **kw)
        seen.append(rig.session.resolver.keys_focus(act))

    rig.session.resolver.rebind_keys_focus = spy  # type: ignore[method-assign]
    await put_then(rig)
    assert seen == [POST] and rig.bound[-1] == "Post"  # never the put target's label (the address bar)


@pytest.mark.asyncio
async def test_fresh_secure_focus_is_secure_target(monkeypatch: Any) -> None:
    pins(monkeypatch)
    rig = Rig(lambda i: [bar(True, secure=True, value=None), web(False), post(), plain()])
    _, done = await put_then(rig)
    assert done.decision is not None and done.decision.outcome is Outcome.DENY
    assert rules(done)[0] == "deny.secure_field" and "secure-target" in reasons(done)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fresh",
    [
        lambda i: [bar(True), web(True), post(), plain()],  # several
        lambda i: [
            bar(),
            web(False),
            post(),
            plain(),
            element("e77", "AXTextField", "New", flags=("enabled", "editable", "focused")),
        ],  # trimmed / new
    ],
    ids=["several", "unshown"],
)
async def test_several_or_trimmed_focus_is_secure_unknown(monkeypatch: Any, fresh: Any) -> None:
    pins(monkeypatch)
    rig = Rig(fresh)
    _, done = await put_then(rig)
    assert rules(done)[0] == "deny.secure_field" and "secure-unknown" in reasons(done)


@pytest.mark.asyncio
async def test_no_step_observation_is_refused_as_today(monkeypatch: Any) -> None:
    pins(monkeypatch)
    rig = Rig(lambda i: screen(bar_focus=True, focus="bar") if i == 1 else None)
    _, done = await put_then(rig)
    assert done.decision is None and rig.records()[-1]["rule_ids"] == ["deny.recheck_failed"]
    assert len(rig.kinds) == 0 and len(rig.acts()) == 1


@pytest.mark.asyncio
async def test_unreachable_step_is_refused_as_today(monkeypatch: Any) -> None:
    pins(monkeypatch)
    rig = Rig(after_put(bar_focus=True, focus="bar"))
    real = rig._body

    def off(elements: Any, i: int) -> Any:
        got = real(elements, i)
        return got.model_copy(update={"reach": "off_space", "elements": []}) if i == 2 else got

    rig._body = off  # type: ignore[method-assign]
    _, done = await put_then(rig)
    assert done.decision is None and rig.records()[-1]["rule_ids"] == ["deny.unreachable"]
    assert len(rig.acts()) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("combo", ["cmd+l", "cmd+t"])
async def test_shortcut_after_a_tap_runs(combo: str) -> None:
    rig = Rig(lambda i: screen(focus="plain"))
    await rig.submit(Verb.TAP, "e5")  # a web button tap in Chrome is label.unknown today; it still goes stale
    assert rig.session.resolver.focus_stale
    _, done = await rig.submit(Verb.KEYS, combo=combo)
    assert done.decision is not None and done.decision.outcome is Outcome.ALLOW, rules(done)
    assert "deny.secure_field" not in rules(done)
    assert rig.acts()[-1].body.args.combo == combo and rig.acts()[-1].body.focus_fp == PLAIN


@pytest.mark.asyncio
async def test_stale_typing_key_is_never_rebound() -> None:
    def field(i: int) -> list[dict[str, Any]]:
        return [bar(True), web(False), post(), plain()]

    rig = Rig(field)
    await rig.submit(Verb.TAP, "e5")
    for combo in ("a", "space", "delete"):
        _, done = await rig.submit(Verb.KEYS, combo=combo)
        assert rules(done)[:1] == ("deny.secure_field",) and "secure-unknown" in reasons(done), combo
    assert rig.bound[1:] == [None, None, None]


@pytest.mark.asyncio
async def test_not_stale_is_judged_as_today(monkeypatch: Any) -> None:
    pins(monkeypatch)
    rig = Rig(
        lambda i: screen(bar_focus=True, value="goa", focus="bar"), turn=screen(focus="post"), labels=ALL_ON
    )
    _, done = await rig.submit(Verb.KEYS, combo="return")
    assert rig.bound == ["Post"] and rig.kinds == [("return", None)]  # the turn focus, not the step's
    assert done.decision is not None and done.decision.outcome is Outcome.CONFIRM_MUST
    assert rig.session.resolver.keys_focus(rig.act(Verb.KEYS, combo="return")) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fresh",
    [
        lambda i: [bar(True, "javascript:x"), web(False), post(), plain()],
        lambda i: [bar(True, "goa", container="sheet"), web(False), post(), plain()],
        lambda i: [bar(True, "goa", window_default_button=True), web(False), post(), plain()],
        lambda i: [bar(True, "goa", in_web=None), web(False), post(), plain()],
    ],
    ids=["javascript", "sheet", "default-button", "in-web-unknown"],
)
async def test_fresh_value_still_vetted(monkeypatch: Any, fresh: Any) -> None:
    pins(monkeypatch)
    rig = Rig(fresh)
    _, done = await put_then(rig)
    assert done.decision is not None and done.decision.outcome in (Outcome.CONFIRM_MUST, Outcome.DENY)
    assert rig.kinds == [("return", None)] and OMNIBOX_RETURN not in reasons(done)
    off = Rig(fresh, labels=LABELS_OFF)
    _, denied = await put_then(off)
    assert denied.decision is not None and denied.decision.outcome is Outcome.DENY


@pytest.mark.asyncio
async def test_a_stop_after_the_step_observe_wins(monkeypatch: Any) -> None:
    pins(monkeypatch)
    rig: Rig

    def stop_on_return(i: int) -> list[dict[str, Any]]:
        if i == 2:
            rig.session.stop_switch.stop("gesture")
        return screen(bar_focus=True, value="goa", focus="bar")

    rig = Rig(stop_on_return)
    _, done = await put_then(rig)
    assert done.decision is None and rig.records()[-1]["rule_ids"] == ["deny.stopped"]
    assert rig.kinds == [] and len(rig.acts()) == 1


@pytest.mark.asyncio
async def test_live_keys_adds_no_observe(monkeypatch: Any) -> None:
    pins(monkeypatch)
    rig = Rig(after_put(bar_focus=True, value="goa", focus="bar"))
    await put_then(rig)
    with_rebind = rig.observes
    monkeypatch.setattr(session_steps, "_rebind_keys", lambda *a: None)
    plain_rig = Rig(after_put(bar_focus=True, value="goa", focus="bar"))
    await put_then(plain_rig)
    assert with_rebind == plain_rig.observes == 2  # one per act step


# --- the confirmed path (Rev 1 items 1 and 3) --------------------------------------------------------------


@pytest.mark.asyncio
async def test_confirmed_path_rechecks_against_the_judged_fresh_focus(monkeypatch: Any) -> None:
    pins(monkeypatch)
    rig = Rig(after_put(focus="post"), labels=ALL_ON)
    a, held = await put_then(rig)
    assert held.event == "held" and held.decision is not None
    calls: list[Any] = []
    real = rig.session.resolver.rebind_keys_focus
    rig.session.resolver.rebind_keys_focus = lambda *x, **k: (calls.append(x), real(*x, **k))  # type: ignore
    done = await rig.card(a, held)
    assert done is not None and done.event != "denied", rig.records()[-1]
    assert calls == []  # the confirmed path never re-binds
    ret = rig.acts()[-1]
    assert ret.body.args.combo == "return" and ret.body.focus_fp == POST and POST != WEB
    assert len(rig.prompter.shown) == 1


@pytest.mark.asyncio
async def test_focus_moved_to_another_shown_row_during_the_card_is_refused(monkeypatch: Any) -> None:
    pins(monkeypatch)
    rig = Rig(lambda i: screen(focus="post") if i <= 2 else screen(focus="plain"), labels=ALL_ON)
    a, held = await put_then(rig)
    done = await rig.card(a, held)
    assert done is not None and rig.records()[-1]["rule_ids"] == ["deny.focus_moved"]
    assert len(rig.acts()) == 1  # the put only


@pytest.mark.asyncio
async def test_first_line_held_return_confirmed_still_acts() -> None:
    rig = Rig(lambda i: screen(focus="post"), turn=screen(focus="post"), labels=ALL_ON)
    a, held = await rig.submit(Verb.KEYS, combo="return")
    assert held.event == "held"
    done = await rig.card(a, held)
    assert done is not None and rig.acts() and rig.acts()[-1].body.focus_fp == POST


@pytest.mark.asyncio
async def test_second_keys_without_its_own_observation_is_stale(monkeypatch: Any) -> None:
    pins(monkeypatch)
    rig = Rig(after_put(bar_focus=True, value="goa", focus="bar"), live=False)  # Rehearsal: direct submit
    await rig.submit(Verb.TAP, "e3")
    _, first = await rig.submit(Verb.KEYS, combo="return")
    assert first.decision is not None and first.decision.would is Outcome.ALLOW, rules(first)
    rig.session.steps.observe = None
    _, second = await rig.submit(Verb.KEYS, combo="return")
    assert rules(second)[0] == "deny.secure_field" and "secure-unknown" in reasons(second)


@pytest.mark.asyncio
async def test_leftover_rebind_is_cleared_on_entry(monkeypatch: Any) -> None:
    pins(monkeypatch)
    rig = Rig(after_put(bar_focus=True, value="goa", focus="bar"), live=False)
    await rig.submit(Verb.TAP, "e3")
    other = rig.act(Verb.KEYS, combo="return")
    row = next(r for r in rig.session.resolver.shown_rows() if r.ref == "e3")
    rig.session.resolver.rebind_keys_focus(other, row, modal=False, consent=False)  # a leftover for `other`
    rig.session.barrier.rebound(other, BAR)
    _, typed = await rig.submit(Verb.KEYS, combo="a")
    assert rules(typed)[0] == "deny.secure_field" and rig.bound[-1] is None


@pytest.mark.asyncio
async def test_another_agents_keys_never_look_or_rebind(monkeypatch: Any) -> None:
    pins(monkeypatch)
    rig = Rig(after_put(bar_focus=True, value="goa", focus="bar"), live=False)
    await rig.submit(Verb.TAP, "e3")
    calls: list[Any] = []
    rig.session.resolver.rebind_keys_focus = lambda *a, **k: calls.append(a)  # type: ignore[method-assign]
    mine = rig.act(Verb.KEYS, combo="return")
    other = replace(mine, agent=AgentRef(id=AgentId("agt_other"), name="Other"))
    await rig.session.submit(other)
    assert calls == [] and rig.observes == 0


@pytest.mark.asyncio
async def test_a_raising_rehearsal_observe_is_judged_as_today(monkeypatch: Any) -> None:
    pins(monkeypatch)
    rig = Rig(after_put(bar_focus=True, value="goa", focus="bar"), live=False)
    await rig.submit(Verb.TAP, "e3")

    async def boom(_action: Any = None) -> Any:
        raise RuntimeError("the link broke")

    rig.session.steps.observe = boom
    _, done = await rig.submit(Verb.KEYS, combo="return")
    assert rules(done)[0] == "deny.secure_field" and "secure-unknown" in reasons(done)
    assert rig.session.barrier.quiet is True  # no other focus look this turn
