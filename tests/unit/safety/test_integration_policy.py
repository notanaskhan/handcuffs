"""integrations (ADR 0085): the gate's side of the calendar / reminders / contacts tools beyond the matrix: a
change that notifies attendees is a send (asks with the shipped setting, runs with a note under "never_ask",
Sends off denies), the attendee fact fails closed, the pinned floor, the kinds, and the input body an
`integration` decision may carry (rebuilt from the Action's args, refused when the step differs). Offline."""

import asyncio
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest

from hc.core.action import Action, Verb
from hc.core.claims import ClaimRegistry
from hc.core.ids import AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.cu.integration_step import build
from hc.cu.integrations import IntegrationReq
from hc.safety.confirm_rules import default_rules
from hc.safety.cu_body import input_body
from hc.safety.gate import Gate, GateContext, GateDecision, Mode, Outcome
from hc.safety.integration_body import ACTION_KEYS, integration_args
from hc.safety.labels import Labels
from hc.safety.policy import Kind, Situation, parse_policy
from hc.safety.policy_kinds import base_kind
from hc.safety.stages import default_stages
from hc.session.send_policy import send_rules
from hc.wire.integration import IntegrationEvent
from unit.safety.test_policy_table import _set_cell

AGENT = AgentRef(id=AgentId("agt_int"), name="A")
FRONT = AppRef(bundle_id="com.apple.Safari", pid=4242, name="Safari")
VAULT = AppRef(bundle_id="com.1password.1password", pid=77, name="1Password")
SHOT = "shot_0123456789abcdef"
EVENT = IntegrationEvent(id="E1:1", title="Design review", start="2026-12-25T15:00", end="2026-12-25T16:00",
                         all_day=False, location=None, calendar="Work", has_attendees=True,
                         join_link=None, repeats=False)  # fmt: skip
MOVE = IntegrationReq("calendar", "move", start="2026-12-25T16:00", end="2026-12-25T17:00", id="E1:1")


def step(req: IntegrationReq, op: str, event: IntegrationEvent | None, app: AppRef = FRONT) -> Any:
    return build(req, op, event, shot_id=SHOT, agent=AGENT, app=app, turn=TurnId("trn_i"), line_no=1)


def judge(action: Action, view: Any, *, never_ask: bool = False, sends: bool = True) -> GateDecision:
    reg = ClaimRegistry()
    reg.claim(AGENT, action.app)
    ctx = GateContext(resolver=view, mode=Mode.LIVE, ui_language="en", allowed_apps=(action.app,), claims=reg,
                      labels=Labels(agent=AGENT, reads=True, types=True, sends=sends, spends=True),
                      self_bundle_ids=frozenset({"dev.handcuffs.client"}))  # fmt: skip
    rules = send_rules(never_ask) or default_rules()
    return asyncio.run(Gate(default_stages(rules)).decide(action, ctx))


@pytest.mark.parametrize(("req", "op"), [
    (IntegrationReq("calendar", "list", span="today"), "list"),
    (IntegrationReq("calendar", "create", start="2026-12-26T09:00", end="2026-12-26T10:00", title="Focus"),
     "create"),
    (IntegrationReq("reminders", "create", title="Milk"), "create"),
    (IntegrationReq("reminders", "complete", id="R1"), "complete"),
    (IntegrationReq("contacts", "resolve", name="Sam"), "resolve"),
    (MOVE, "stat"),
])  # fmt: skip
def test_reads_and_own_changes_just_run(req: IntegrationReq, op: str) -> None:
    action, view = step(req, op, None)
    assert judge(action, view).outcome is Outcome.ALLOW


def test_an_own_event_move_and_delete_just_run() -> None:
    own = EVENT.model_copy(update={"has_attendees": False})
    for req in (MOVE, IntegrationReq("calendar", "delete", id="E1:1")):
        action, view = step(req, req.op, own)
        assert judge(action, view).outcome is Outcome.ALLOW, req.op


def test_an_attendee_change_is_a_send_that_follows_the_send_setting() -> None:
    for req in (MOVE, IntegrationReq("calendar", "delete", id="E1:1")):
        action, view = step(req, req.op, EVENT)
        asked = judge(action, view)
        assert asked.outcome is Outcome.CONFIRM_MUST and "always_confirm.send" in asked.rule_ids
        ran = judge(action, view, never_ask=True)
        assert ran.outcome is Outcome.ALLOW and "note:always_confirm.send" in ran.reasons
        off = judge(action, view, never_ask=True, sends=False)
        assert off.outcome is Outcome.DENY and "label.sends" in off.rule_ids


@pytest.mark.parametrize("attendees", ["0", "", 2, -1])
def test_an_unreadable_attendee_fact_reads_as_attendees(attendees: object) -> None:
    action, view = step(MOVE, "move", EVENT.model_copy(update={"has_attendees": False}))
    odd = replace(action, args={**action.args, "attendees": attendees})
    assert judge(odd, view).outcome is not Outcome.ALLOW


def test_a_password_manager_in_front_still_denies() -> None:
    action, view = step(IntegrationReq("calendar", "list", span="today"), "list", None, app=VAULT)
    assert judge(action, view).outcome is Outcome.DENY


def test_the_attendee_send_is_a_pinned_ask_floor() -> None:
    with pytest.raises(Exception, match="pinned to ask"):
        parse_policy(_set_cell(Situation.SEND_CONTROL, Kind.CALENDAR_CHANGE, "allow"))


def test_kinds_by_capability_and_an_unknown_one_is_a_calendar_change() -> None:
    action, _ = step(IntegrationReq("contacts", "resolve", name="Sam"), "resolve", None)
    assert base_kind(action) is Kind.CONTACTS_READ
    assert base_kind(replace(action, args={**action.args, "op": "share"})) is Kind.CALENDAR_CHANGE


def test_the_body_is_rebuilt_from_the_action_and_binds_the_judged_facts() -> None:
    action, view = step(MOVE, "move", EVENT)
    decision = SimpleNamespace(action_id=action.id, decision_id="dec_1")
    body = input_body(decision, action, SimpleNamespace(resolver=view))
    assert body is not None and body["member"] == "integration"
    assert body["app"] == {"bundle_id": "integration.calendar", "pid": None}
    judged = body["args"]["integration"]["judged"]
    assert judged == {"has_attendees": True, "start": "2026-12-25T15:00", "end": "2026-12-25T16:00",
                      "collection": "Work"}  # fmt: skip
    assert "deletes" not in body["args"]["integration"]
    assert all(v is None for k, v in body["args"].items() if k != "integration")
    # the step's args must equal the Action's: a changed time, or a lost fact, mints nothing
    other, _ = step(replace(MOVE, start="2026-12-25T18:00"), "move", EVENT)
    assert input_body(decision, other, SimpleNamespace(resolver=view)) is None
    lost = replace(action, args={**action.args, "was_start": ""})
    assert integration_args(lost) is None


def test_the_args_shape_is_exact() -> None:
    action, _ = step(IntegrationReq("calendar", "list", span="today"), "list", None)
    assert set(action.args) == ACTION_KEYS and action.verb is Verb.INTEGRATION
    assert integration_args(replace(action, args={**action.args, "extra": 1})) is None
    assert integration_args(replace(action, args={**action.args, "span": "forever"})) is None
    assert integration_args(replace(action, args={**action.args, "start": "tomorrow"})) is None
    assert integration_args(replace(action, args={**action.args, "op": "stat"})) is None  # no purpose
    assert integration_args(replace(action, args={**action.args, "attendees": 1})) is None  # not judged
    assert integration_args(replace(action, verb=Verb.FILE)) is None


def test_more_than_three_deletes_in_a_task_ask_and_an_unreadable_count_asks() -> None:
    own = EVENT.model_copy(update={"has_attendees": False})
    delete = IntegrationReq("calendar", "delete", id="E1:1")
    third, view = step(delete, "delete", own)
    assert judge(replace(third, args={**third.args, "deletes": 2}), view).outcome is Outcome.ALLOW
    for count in (3, 9, "x"):
        d = judge(replace(third, args={**third.args, "deletes": count}), view, never_ask=True)
        assert d.outcome is Outcome.CONFIRM_MUST and "always_confirm.delete" in d.rule_ids, count


def test_a_reminder_complete_binds_its_list_and_needs_it() -> None:
    from hc.wire.integration import IntegrationReminder

    todo = IntegrationReminder(id="R1", title="Milk", due=None, list="Home", done=False)
    req = IntegrationReq("reminders", "complete", id="R1")
    action, view = build(req, "complete", None, shot_id=SHOT, agent=AGENT, app=FRONT, turn=TurnId("trn_i"),
                         line_no=1, todo=todo)  # fmt: skip
    assert integration_args(action)["judged"] == {"has_attendees": False, "start": None, "end": None,  # type: ignore[index]
                                                  "collection": "Home"}  # fmt: skip
    assert judge(action, view).outcome is Outcome.ALLOW
    assert integration_args(replace(action, args={**action.args, "was_collection": ""})) is None
