"""vision-core: a computer-use decision mints only an `input` ticket, built from the step the gate judged; an
element-table decision never mints one."""

import asyncio
from dataclasses import replace

import pytest

from hc.core.action import Action, Verb
from hc.core.claims import ClaimRegistry
from hc.core.ids import ActionId
from hc.cu.view import CuView, target_info
from hc.safety.cu_body import CuStep, input_body
from hc.safety.gate import Gate, GateContext, Mode
from hc.safety.intent import TargetInfo
from hc.safety.tickets import LiveBinding, TicketError, TicketKeys
from unit.safety.ticket_support import AGENT, NOTES, TURN, Table

SHOT = "shot_0123456789abcdef"
ARGS = {"point": {"x": 5, "y": 6}, "to": None, "text": None, "direction": None, "amount": None,
        "repeat": None,
        "duration_ms": None, "mods": None}  # fmt: skip


class Allow:
    name = "allow"

    def __call__(self, action: Action, ctx: GateContext) -> object:
        from hc.safety.gate import Outcome, StageResult

        return StageResult(Outcome.ALLOW)


def click(**args: object) -> Action:
    return Action(id=ActionId.new(), agent=AGENT, app=NOTES, verb=Verb.TAP, target="e1", turn=TURN, line_no=1,
                  args={"cu": "left_click", "x": 5, "y": 6, **args})  # fmt: skip


def ctx(resolver: object) -> GateContext:
    claims = ClaimRegistry()
    claims.claim(AGENT, NOTES)
    return GateContext(resolver=resolver, mode=Mode.LIVE, allowed_apps=(NOTES,), claims=claims)


def view(**step: object) -> CuView:
    fields = {
        "shot_id": SHOT,
        "member": "left_click",
        "args": ARGS,
        "fingerprint": "fp_00000000000000aa",
        **step,
    }
    return CuView(CuStep(**fields), target=target_info(None))  # type: ignore[arg-type]


def decide(action: Action, resolver: object) -> object:
    return asyncio.run(Gate([Allow()]).decide(action, ctx(resolver)))


def test_a_cu_decision_mints_an_input_ticket_only() -> None:
    keys = TicketKeys()
    keys.new_session()
    action = click()
    decision = decide(action, view())
    binding = LiveBinding("msg_testarm00001", 1)
    with pytest.raises(TicketError):
        keys.issuer().issue(decision, action, binding=binding, kind="act")  # type: ignore[arg-type]
    ticket = keys.issuer().issue(decision, action, binding=binding, kind="input")  # type: ignore[arg-type]
    body = ticket.body()
    assert body["member"] == "left_click" and body["args"]["point"] == {"x": 5, "y": 6}
    assert body["app"] == {"bundle_id": "com.apple.Notes", "pid": 10} and body["shot_id"] == SHOT


def test_an_element_table_decision_never_mints_input() -> None:
    keys = TicketKeys()
    keys.new_session()
    action = Action(
        id=ActionId.new(), agent=AGENT, app=NOTES, verb=Verb.TAP, target="e1", turn=TURN, line_no=1
    )
    decision = decide(action, Table())
    with pytest.raises(TicketError):
        keys.issuer().issue(decision, action, binding=LiveBinding("msg_testarm00001", 1), kind="input")  # type: ignore[arg-type]


@pytest.mark.parametrize("change", [
    {"member": "right_click"},  # not the member the Action names
    {"args": {**ARGS, "point": {"x": 7, "y": 6}}},  # not the point the gate judged
    {"shot_id": "shot_nope"},
    {"fingerprint": "fp_bad"},
    {"args": {**ARGS, "extra": 1}},
])  # fmt: skip
def test_no_body_unless_the_step_agrees_with_the_action(change: dict[str, object]) -> None:
    from hc.safety.gate import GateDecision, Outcome

    action = click()
    decision = GateDecision("dec_1", action.id, AGENT, NOTES, Mode.LIVE, Outcome.ALLOW, None, (), (), 0.0)
    assert input_body(decision, action, ctx(view())) is not None
    assert input_body(decision, action, ctx(view(**change))) is None


def test_typed_text_must_be_what_the_gate_read() -> None:
    from hc.safety.gate import GateDecision, Outcome

    action = Action(id=ActionId.new(), agent=AGENT, app=NOTES, verb=Verb.PUT, target="e1", turn=TURN,
                    line_no=1,
                    args={"cu": "type", "text": "hello", "at": "selection"})  # fmt: skip
    decision = GateDecision("dec_1", action.id, AGENT, NOTES, Mode.LIVE, Outcome.ALLOW, None, (), (), 0.0)
    step = {"member": "type", "args": {**ARGS, "point": None, "text": "hello"}}
    assert input_body(decision, action, ctx(view(**step))) is not None
    other = replace(view(**step).cu_step, args={**ARGS, "point": None, "text": "rm -rf"})
    assert input_body(decision, action, ctx(CuView(other, target=TargetInfo("AXTextField", "x")))) is None
