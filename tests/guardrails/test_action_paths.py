"""F048: every path that can produce an act goes through the gate and gets a ticket (docs/sprints/F048.md).

The registry is checked against the AST scans. Each registered path is driven end to end with fakes, and
every act it produces must carry a recorded gate decision and a valid ticket. Planted-module meta tests live
in test_action_paths_meta.py.
"""

import json
from pathlib import Path

import pytest

import hc.session.session as session_module
from guardrails import action_path_drivers as drivers
from guardrails.action_future import FUTURE, future_violations
from guardrails.action_path_drivers import (
    CONFIRMED,
    DRIVERS,
    FAILURES,
    OUTSIDE,
    SUBMIT,
    Case,
    Log,
    assert_every_act_gated,
    play,
    ready,
    rig,
)
from guardrails.action_path_scan import uses, violations
from guardrails.action_paths import NOT_PATHS, PATHS, RUN_ONCE, SESSION
from hc.act.dispatcher import Dispatched, Dispatcher
from hc.core.action import Verb
from hc.safety.gate import Gate, Outcome, allowed_live
from hc.safety.tickets import TicketKeys
from hc.safety.tiers import Tier, tier_for
from hc.wire.codec import Act, dump
from unit.safety.ticket_support import Fixed, act, live_ctx

ROOT = Path(__file__).parents[2]
CASES = [
    pytest.param(name, case, id=f"{name}:{case.label}") for name, cases in DRIVERS.items() for case in cases
]


def features() -> list[dict[str, object]]:
    data = json.loads((ROOT / "docs/features.json").read_text(encoding="utf-8"))
    return data if isinstance(data, list) else data["features"]


# --- the registry against the scans -------------------------------------------------------------------------


def test_real_tree_is_clean() -> None:
    assert violations(ROOT) == []


def test_scanned_entries_and_callers_are_exactly_the_registered_ones() -> None:
    import ast

    found = []
    for root in ("brain/hc", "bench", "tools"):
        for path in sorted((ROOT / root).rglob("*.py")):
            found += uses(path.relative_to(ROOT).as_posix(), ast.parse(path.read_text(encoding="utf-8")))
    calls = {(f"{u.module}:{u.scope}", u.name) for u in found if u.kind == "call"}
    entries = {where for where, name in calls if name in {"dispatch", "dispatch_confirmed"}}
    assert entries == {f"{SESSION}:Session.submit", f"{SESSION}:Session.submit_confirmed"}
    callers = {where for where, name in calls if name in {"submit", "submit_confirmed"}}
    registered = {
        f"{RUN_ONCE}:_turn",
        "brain/hc/session/live_confirm.py:LiveConfirm.resolve",  # F183
        "brain/hc/session/bring_forward.py:step",
        "brain/hc/session/bring_forward.py:rebring",  # L5b: after a card's Yes
        "brain/hc/session/undo_step.py:_undo",  # F063
        "brain/hc/session/focus_put.py:bind",  # interact: `put focus`, submitted as a put to its fresh focus
        "brain/hc/cu/calls.py:Runner.submit_step",  # vision-core: a computer-use step (file-tools too)
        "brain/hc/cu/calls.py:Runner._gate_read",  # vision-core: a read-only member, gated too
    }  # F053
    assert callers == registered | {f"{m}:{s}" for m, s, c in NOT_PATHS if c.endswith("submit")}


def test_bare_submit_strings_are_data() -> None:
    for rel in (
        "brain/hc/safety/intent.py",
        "brain/hc/safety/label_stage.py",
        "brain/hc/session/confirm_fields.py",  # the WHY table moved here (F138)
    ):
        assert "submit" in (ROOT / rel).read_text(encoding="utf-8")
    assert violations(ROOT) == []


def test_every_registered_path_has_a_runtime_driver() -> None:
    assert drivers.missing_drivers(PATHS, DRIVERS) == []
    assert all(DRIVERS[name] for name in DRIVERS)


def test_a_path_without_a_driver_fails_with_fix_it_text() -> None:
    import dataclasses

    extra = dataclasses.replace(PATHS[0], name="instant", driver="instant")
    (problem,) = drivers.missing_drivers((*PATHS, extra), DRIVERS)
    assert "instant" in problem and "Fix:" in problem and "action_path_drivers" in problem


def test_production_session_is_never_armed() -> None:
    session = drivers.new_session()
    assert session._dispatcher._armed is session_module._never


# --- future paths -------------------------------------------------------------------------------------------


def test_future_placeholders_hold_on_the_real_tree() -> None:
    assert future_violations(ROOT, features()) == []
    assert {p.name for p in FUTURE} == {"instant", "harness", "mcp", "replay",
                                        "multi_agent"}  # fmt: skip  # F053, F063: PATHS now


@pytest.mark.parametrize("path", FUTURE, ids=lambda p: p.name)
def test_a_reserved_file_appearing_fails(tmp_path: Path, path: object) -> None:
    for rel in path.reserved:  # type: ignore[attr-defined]
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("")
        found = future_violations(tmp_path, [])
        assert any(rel in v and "Fix: move" in v and "action_paths.py" in v for v in found), found
        (tmp_path / rel).unlink()


@pytest.mark.parametrize("path", [p for p in FUTURE if p.feature], ids=lambda p: p.name)
def test_a_feature_passing_while_still_future_fails(tmp_path: Path, path: object) -> None:
    flipped = [{**f, "passes": True} if f.get("id") == path.feature else f for f in features()]  # type: ignore[attr-defined]
    (found,) = future_violations(tmp_path, flipped)
    assert path.feature in found and "still FUTURE" in found  # type: ignore[attr-defined]


# --- runtime: each registered path, end to end --------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("name", "case"), CASES)
async def test_every_act_of_each_path_has_a_gate_decision_and_ticket(
    monkeypatch: pytest.MonkeyPatch, name: str, case: Case
) -> None:
    r = rig(monkeypatch, case)
    run = await play(r)
    log = r.log
    assert_every_act_gated(log)
    produced = ready(log)
    assert len(produced) == len(log.built) == len(log.minted) == case.acts
    assert "act" not in run.link.types()  # sending is F049; the checker covers client acts once it lands
    allowed = {d.decision_id for _, d in log.decisions if allowed_live(d)}
    planner_acts = {done.ticket.decision_id for entry, _, done in produced if entry == SUBMIT and done.ticket}
    assert planner_acts == allowed  # every Live allow produced exactly one act, nothing else did
    if name not in ("planner", "bring_forward", "undo", "vision"):  # F063: undo goes through Session.submit
        ((entry, _, _),) = produced
        assert entry == CONFIRMED
        (grant,) = log.grants
        assert tier_for(grant.decision) is (Tier.HEADS_UP if name == "confirm_now" else Tier.MUST)


@pytest.mark.asyncio
@pytest.mark.parametrize(("name", "case"), CASES)
@pytest.mark.parametrize("mode", ["rehearsal", "live unarmed"])
async def test_no_path_produces_an_act_in_rehearsal_or_unarmed(
    monkeypatch: pytest.MonkeyPatch, name: str, case: Case, mode: str
) -> None:
    r = rig(monkeypatch, case, live=mode != "rehearsal", armed=False)
    run = await play(r)
    assert_every_act_gated(r.log)
    assert ready(r.log) == [] and r.log.built == [] and r.log.minted == []
    assert "act" not in run.link.types()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", FAILURES, ids=lambda c: c.label)
async def test_failure_paths_give_no_extra_act(monkeypatch: pytest.MonkeyPatch, case: Case) -> None:
    r = rig(monkeypatch, case)
    await play(r)
    assert_every_act_gated(r.log)
    assert len(ready(r.log)) == len(r.log.built) == len(r.log.minted) == case.acts
    if case.repeat == 2:
        first, second = [done for entry, _, done in r.log.submits if entry == CONFIRMED]
        assert first.event == "ready" and second.event == "denied" and second.act is None
        records = [json.loads(line) for line in r.session.printed if line.startswith("{")]  # type: ignore[attr-defined]
        # F179 (c): the replayed grant has no held judgment left to re-check against, so the wait barrier
        # refuses it before the ticket issuer (which refuses it too: test_confirm_tickets).
        # web-act: that refusal now re-plans from a fresh look, so it need not be the last record
        denied = [rec["rule_ids"][0] for rec in records if rec.get("event") == "denied"]
        assert "deny.recheck_failed" in denied


# --- the checker can fail -----------------------------------------------------------------------------------


async def foreign() -> tuple[str, object, Dispatched]:
    """A real ready act from a bare Dispatcher under its own session key: no registered path, no spy."""
    keys = TicketKeys()
    key = keys.new_session()
    d = Dispatcher(
        Gate([Fixed(Outcome.ALLOW)]),
        emit=lambda _: None,
        tickets=keys.issuer(),
        armed=lambda: True,
        stopped=lambda: False,
        arm_id=lambda: "msg_testarm00001",  # F049: tickets bind the Live period
    )
    a = act(Verb.TAP, "e1")
    done = await d.dispatch(a, live_ctx())
    assert done.event == "ready"
    return key, a, done


@pytest.mark.asyncio
async def test_checker_refuses_an_act_without_a_ticket() -> None:
    _, a, _ = await foreign()
    log = Log("00" * 32, submits=[(SUBMIT, a, Dispatched(None, "ready", act=Act.model_construct()))])  # type: ignore[list-item]
    with pytest.raises(AssertionError, match="without a gate ticket"):
        assert_every_act_gated(log)


@pytest.mark.asyncio
async def test_checker_refuses_a_ticket_whose_decision_this_run_never_made() -> None:
    key, a, done = await foreign()
    with pytest.raises(AssertionError, match="no gate decision recorded"):
        assert_every_act_gated(Log(key, submits=[(SUBMIT, a, done)]))  # type: ignore[list-item]


@pytest.mark.asyncio
async def test_checker_refuses_an_act_for_another_action() -> None:
    key, a, done = await foreign()
    assert done.decision is not None
    log = Log(key, decisions=[(str(a.id), done.decision)], submits=[(SUBMIT, act(Verb.TAP, "e1"), done)])  # type: ignore[attr-defined]
    with pytest.raises(AssertionError, match="another action"):
        assert_every_act_gated(log)


@pytest.mark.asyncio
async def test_checker_refuses_a_client_act_from_no_path(monkeypatch: pytest.MonkeyPatch) -> None:
    _, _, done = await foreign()  # made first: a new session key forgets every earlier decision record
    r = rig(monkeypatch, DRIVERS["planner"][0])
    await play(r)
    r.log.client.append(done.act)
    with pytest.raises(AssertionError, match=OUTSIDE):
        assert_every_act_gated(r.log)


@pytest.mark.asyncio
async def test_checker_refuses_an_act_built_outside_submit(monkeypatch: pytest.MonkeyPatch) -> None:
    r = rig(monkeypatch, DRIVERS["planner"][0])
    await play(r)
    assert_every_act_gated(r.log)
    # A planted extra producer: the same key and the real (spied) _act_from_ticket, but no Session entry.
    d = Dispatcher(
        Gate([Fixed(Outcome.ALLOW)]),
        emit=lambda _: None,
        tickets=r.keys.issuer(),
        armed=lambda: True,
        stopped=lambda: False,
        arm_id=lambda: "msg_testarm00001",
    )
    assert (await d.dispatch(act(Verb.TAP, "e1"), live_ctx())).event == "ready"
    with pytest.raises(AssertionError, match=OUTSIDE):
        assert_every_act_gated(r.log)


# --- Rev 3: the client check is not vacuous, and the gate is the real one ---------------------------------


async def planner_run(monkeypatch: pytest.MonkeyPatch) -> tuple[Log, Act]:
    r = rig(monkeypatch, DRIVERS["planner"][0])
    await play(r)
    ((_, _, done),) = ready(r.log)
    assert done.act is not None
    return r.log, done.act


@pytest.mark.asyncio
async def test_checker_allows_each_produced_act_on_the_client_once(monkeypatch: pytest.MonkeyPatch) -> None:
    log, produced = await planner_run(monkeypatch)
    log.client.append(produced)
    assert_every_act_gated(log)


@pytest.mark.asyncio
async def test_checker_refuses_an_act_sent_three_times(monkeypatch: pytest.MonkeyPatch) -> None:
    log, produced = await planner_run(monkeypatch)
    log.client += [produced, produced, produced]
    with pytest.raises(AssertionError, match=OUTSIDE):
        assert_every_act_gated(log)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["bytes", "str", "dict"])
async def test_checker_refuses_a_client_message_that_is_not_a_wire_model(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    log, produced = await planner_run(monkeypatch)
    edited = dump(produced).replace('"live":true', '"live":false')
    log.client.append({"bytes": edited.encode(), "str": edited, "dict": {"type": "act"}}[kind])
    with pytest.raises(AssertionError, match="not a parsed wire message"):
        assert_every_act_gated(log)


def test_rig_refuses_a_patched_gate_decide(monkeypatch: pytest.MonkeyPatch) -> None:
    real = Gate.decide

    async def decide(self: Gate, action: object, ctx: object) -> object:
        return await real(self, action, ctx)  # type: ignore[arg-type]

    monkeypatch.setattr(Gate, "decide", decide)
    with pytest.raises(AssertionError, match=r"Gate\.decide"):
        rig(monkeypatch, DRIVERS["planner"][0])
