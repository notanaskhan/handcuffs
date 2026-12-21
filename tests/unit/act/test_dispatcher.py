"""F019: dispatcher in Rehearsal (docs/sprints/F019.md, rev 2)."""

import asyncio
import inspect
import json
from typing import Any

import pytest

from hc.act.dispatcher import Dispatched, Dispatcher
from hc.core.action import Action, Verb
from hc.core.claims import ClaimRegistry
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.printable import safe_text
from hc.core.refs import AgentRef, AppRef
from hc.lang.actions import to_action
from hc.lang.parser import Command, parse_line
from hc.observe import table
from hc.safety.gate import Gate, GateContext, GateDecision, Mode, Outcome
from hc.safety.intent import TargetInfo
from hc.safety.stages import default_stages
from unit.safety.gate_support import all_on

AGENT = AgentRef(id=AgentId("agt_1"), name="Ada")
NOTES = AppRef(bundle_id="com.apple.Notes", pid=10, name="Notes")
SAFARI = AppRef(bundle_id="com.apple.Safari", pid=11, name="Safari")
TURN = TurnId("trn_1")
TARGETS = {
    "e1": TargetInfo("AXButton", "Open", context="none"),  # a standard Notes window (F137)
    "e2": TargetInfo("AXButton", "Send", context="none"),
    "e3": TargetInfo("AXTextField", "Title", context="none"),
    "e9": TargetInfo("AXSecureTextField", "Password", secure=True),
}


class Stub:
    def __init__(self, **targets: Any) -> None:
        self.targets = {**TARGETS, **targets}

    def resolve(self, ref: str) -> Any:
        return self.targets.get(ref)

    def focused(self) -> Any:
        return TARGETS["e3"]


class FakeClient:
    """Records every message it is given; the dispatcher has no way to give it one."""

    def __init__(self) -> None:
        self.sent: list[Any] = []

    async def send(self, message: Any) -> None:
        self.sent.append(message)


def held(*apps: AppRef, agent: AgentRef = AGENT) -> ClaimRegistry:
    claims = ClaimRegistry()
    for app in apps:
        claims.claim(agent, app)
    return claims


def ctx(mode: Mode = Mode.REHEARSAL, claims: ClaimRegistry | None = None, **targets: Any) -> GateContext:
    return GateContext(
        resolver=Stub(**targets),
        mode=mode,
        ui_language="en",
        allowed_apps=(NOTES, SAFARI),
        claims=claims or held(NOTES),
        labels=all_on(AGENT),
    )


def harness() -> tuple[Dispatcher, list[str]]:
    lines: list[str] = []
    return Dispatcher(Gate(default_stages()), emit=lines.append, stopped=lambda: False), lines


def action_for(line: str, n: int = 1, app: AppRef = NOTES) -> Action:
    command = parse_line(line, n)
    assert isinstance(command, Command), command
    return to_action(command, agent=AGENT, app=app, turn=TURN)


def run(d: Dispatcher, a: Any, c: Any) -> Dispatched:
    result = asyncio.run(d.dispatch(a, c))
    assert result.sent is False
    return result


SCRIPT = ["tap e1", "tap e2", 'put e3 "Groceries" at end', 'say "Added it."', "wait 300"]
EXPECTED = [
    ('planned: [Ada · Notes] tap e1 "Open"  (would do)', "rehearse", "allow"),
    ('planned: [Ada · Notes] tap e2 "Send"  (would ask you first)', "rehearse", "confirm_must"),
    # F063: the pre-undo guard is gone, so the planned line has no "(Live: blocked until undo is ready)"
    ('planned: [Ada · Notes] put e3 "Title" at="end" text="Groceries"  (would do)', "rehearse", "allow"),
    ('planned: [Ada · Notes] say text="Added it."  (would do)', "rehearse", "allow"),
    ("planned: [Ada · Notes] wait ms=300  (would do)", "rehearse", "allow"),
]


def test_five_line_script_prints_five_planned_events_and_sends_nothing() -> None:
    d, lines = harness()
    client = FakeClient()
    results = [run(d, action_for(line, n), ctx()) for n, line in enumerate(SCRIPT, 1)]
    assert [r.event for r in results] == ["planned"] * 5
    assert len(lines) == 10
    for n, (human, record, (want, outcome, would)) in enumerate(
        zip(lines[::2], lines[1::2], EXPECTED, strict=True), 1
    ):
        assert human == want
        data = json.loads(record)
        assert (data["event"], data["line_no"], data["turn"], data["outcome"], data["would"]) == (
            "planned",
            n,
            "trn_1",
            outcome,
            would,
        )
        assert data["agent"] == "agt_1" and data["app"] == "com.apple.Notes" and data["decision_id"]
    assert client.sent == []
    # F037 adds the ticket issuer, the arming check and a clock; F034 the stop check; F049 the outbox and
    # the arm id reader. Still no send hook: hc.session.act_send sends.
    assert list(inspect.signature(Dispatcher).parameters) == [
        "gate",
        "emit",
        "tickets",
        "armed",
        "clock",
        "stopped",
        "outbox",
        "arm_id",
        "task_seq",  # F185: the task epoch every ticket binds
    ]
    for name in ("emit", "tickets", "armed", "clock", "outbox", "arm_id", "task_seq"):
        assert inspect.signature(Dispatcher).parameters[name].kind is inspect.Parameter.KEYWORD_ONLY
    assert not any("client" in name or "send" in name for name in vars(d))


def test_secure_field_put_is_denied_and_redacted() -> None:
    d, lines = harness()
    result = run(d, action_for('put e9 "hunter2-secret" at end'), ctx())
    assert result.event == "denied"
    human, record = lines
    assert human.startswith("denied: deny.secure_field  [Ada · Notes] put e9")
    assert "hunter2-secret" not in human + record and "<redacted 14 chars>" in human
    assert json.loads(record)["args"]["text"] == "<redacted 14 chars>"
    assert not any(line.startswith("planned:") for line in lines)


def test_unresolvable_target_put_is_denied_and_redacted() -> None:
    d, lines = harness()
    run(d, action_for('put e77 "hunter2-secret" at end'), ctx())
    assert lines[0].startswith("denied: deny.secure_field") and "hunter2" not in "".join(lines)
    assert 'e77 "?"' in lines[0]


def test_app_outside_the_allowed_list() -> None:
    d, lines = harness()
    other = AppRef(bundle_id="com.apple.Mail", pid=3, name="Mail")
    assert run(d, action_for("tap e1", app=other), ctx()).event == "denied"
    assert lines[0].startswith("denied: deny.not_allowed  [Ada · Mail]")


@pytest.mark.parametrize("outcome_mode", [Mode.LIVE])
def test_live_is_held_never_planned(outcome_mode: Mode) -> None:
    d, lines = harness()
    for line in ("tap e1", "tap e2"):
        assert run(d, action_for(line), ctx(outcome_mode)).event == "held"
    assert all(ln.startswith("held: live input needs gate tickets (F037)") for ln in lines[::2])
    assert run(d, action_for("tap e9"), ctx(outcome_mode)).event == "denied"


class FixedGate:
    def __init__(self, result: Any) -> None:
        self.result = result

    async def decide(self, action: Action, c: GateContext) -> Any:
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


def decision(a: Action, outcome: Outcome, would: Outcome | None, mode: Mode) -> GateDecision:
    return GateDecision("dec_" + "0" * 24, a.id, a.agent, a.app, mode, outcome, would, (), (), 0.0)


def test_unknown_outcomes_fail_closed() -> None:
    a = action_for("tap e1")
    for bad in (
        decision(a, Outcome.REHEARSE, None, Mode.REHEARSAL),
        decision(a, Outcome.ALLOW, None, Mode.REHEARSAL),
        decision(a, Outcome.REHEARSE, Outcome.DENY, Mode.REHEARSAL),
        decision(a, Outcome.REHEARSE, Outcome.ALLOW, Mode.LIVE),
    ):
        lines: list[str] = []
        result = run(Dispatcher(FixedGate(bad), emit=lines.append, stopped=lambda: False), a, ctx())  # type: ignore[arg-type]
        assert result.event == "denied" and lines[0].startswith("denied: gate.internal_error")


def test_gate_errors_and_cancellation() -> None:
    a = action_for("tap e1")
    lines: list[str] = []
    assert (
        run(
            Dispatcher(FixedGate(RuntimeError("x")), emit=lines.append, stopped=lambda: False), a, ctx()
        ).event
        == "denied"
    )  # type: ignore[arg-type]
    assert lines[0].startswith("denied: gate.internal_error")
    quiet: list[str] = []
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            Dispatcher(
                FixedGate(asyncio.CancelledError()), emit=quiet.append, stopped=lambda: False
            ).dispatch(a, ctx())
        )  # type: ignore[arg-type]
    assert quiet == []


def test_bad_input_and_unkeyed_actions() -> None:
    d, lines = harness()
    assert run(d, "tap e1", ctx()).event == "denied"
    assert lines[0] == "denied: gate.bad_input  ?"
    data = json.loads(lines[1])
    assert (data["decision_id"], data["action_id"], data["outcome"], data["rule_ids"]) == (
        None,
        None,
        "deny",
        ["gate.bad_input"],
    )
    unkeyed = Action(id=ActionId.new(), agent=AGENT, app=NOTES, verb=Verb.TAP, target="e1")
    assert run(d, unkeyed, ctx()).event == "denied" and lines[2].startswith("denied: gate.bad_input")
    with pytest.raises((TypeError, ValueError)):
        to_action(Command(Verb.TAP, 0, "e1"), agent=AGENT, app=NOTES, turn=TURN)
    with pytest.raises(TypeError):
        to_action(Command(Verb.TAP, 1, "e1"), agent=AGENT, app=NOTES, turn="trn_1")  # type: ignore[arg-type]


def test_resolver_failure_shows_a_question_mark() -> None:
    class Broken(Stub):
        def resolve(self, ref: str) -> Any:
            raise RuntimeError("down")

    d, lines = harness()
    c = GateContext(
        resolver=Broken(), mode=Mode.REHEARSAL, ui_language="en", allowed_apps=(NOTES,), claims=held(NOTES)
    )
    run(d, action_for("tap e1"), c)
    assert 'tap e1 "?"' in lines[0]


def test_hostile_text_is_escaped_and_capped() -> None:
    rlo, zwj = "‮", "‍"
    d, lines = harness()
    hostile = TargetInfo("AXButton", f"Op{rlo}en{zwj}\nnow")
    run(d, action_for('say "hi\\nthere' + zwj + '"'), ctx())
    run(d, action_for("tap e5"), ctx(e5=hostile))
    run(d, action_for('put e3 "' + "x" * 1_900 + '" at end'), ctx())
    for human in lines[::2]:
        assert "\n" not in human and rlo not in human and zwj not in human and len(human) <= 600
    assert "\\u200d" in lines[0] and "\\u202e" in lines[2]
    for record in lines[1::2]:
        assert chr(0x2028) not in record and record.isascii() and "\n" not in record
    text = json.loads(lines[5])["args"]["text"]
    assert len(text) == 500 and text.endswith("…")


def test_json_arg_cap_boundary() -> None:
    d, lines = harness()
    run(d, action_for('say "' + "y" * 500 + '"'), ctx())
    run(d, action_for('say "' + "y" * 501 + '"'), ctx())
    assert json.loads(lines[1])["args"]["text"] == "y" * 500
    assert json.loads(lines[3])["args"]["text"] == "y" * 499 + "…"


def test_launch() -> None:
    d, lines = harness()
    run(d, action_for('launch "safari"'), ctx())
    # F192 D10 (was `launch com.apple.safari`): the catalog entry, quoted, and its exact id
    assert lines[0] == 'planned: [Ada · Notes] open "Safari" (com.apple.Safari)  (would do)'
    assert json.loads(lines[1])["launch_bundle_id"] == "com.apple.Safari"
    run(d, action_for('launch "Calculator"'), ctx())
    assert lines[2].startswith("denied: launch.unknown") and "Calculator" not in lines[2]  # was not_allowed
    assert json.loads(lines[3])["launch_bundle_id"] is None


def test_safe_text_moved_to_core_and_is_re_exported() -> None:
    assert table.safe_text is safe_text


# --- review fixes -------------------------------------------------------------------------------------


def test_heads_up_is_planned_in_rehearsal_and_held_in_live() -> None:
    a = action_for("tap e1")
    for mode, want in ((Mode.REHEARSAL, "planned"), (Mode.LIVE, "held")):
        outcome = Outcome.REHEARSE if mode is Mode.REHEARSAL else Outcome.CONFIRM_HEADS_UP
        would = Outcome.CONFIRM_HEADS_UP if mode is Mode.REHEARSAL else None
        lines: list[str] = []
        d = Dispatcher(FixedGate(decision(a, outcome, would, mode)), emit=lines.append, stopped=lambda: False)  # type: ignore[arg-type]
        assert run(d, a, ctx()).event == want
        if want == "planned":
            assert lines[0].endswith("(would give a heads-up)")


def test_fail_closed_json_agrees_with_the_human_line() -> None:
    a = action_for("tap e1")
    bad = GateDecision(
        "dec_" + "0" * 24, a.id, a.agent, a.app, Mode.REHEARSAL, Outcome.ALLOW, None, ("x.y",), (), 0.0
    )
    lines: list[str] = []
    run(Dispatcher(FixedGate(bad), emit=lines.append, stopped=lambda: False), a, ctx())  # type: ignore[arg-type]
    data = json.loads(lines[1])
    assert lines[0].startswith("denied: gate.internal_error")
    assert (data["event"], data["outcome"], data["rule_ids"]) == (
        "denied",
        "deny",
        ["gate.internal_error", "x.y"],
    )


class Boom:
    name = "boom"

    def __call__(self, a: Action, c: GateContext) -> Any:
        raise RuntimeError("stage crashed")


class Other:
    name = "other"

    def __call__(self, a: Action, c: GateContext) -> Any:
        from hc.safety.gate import StageResult

        return StageResult(Outcome.DENY, ("deny.other",))


@pytest.mark.parametrize("first", [Boom(), Other()])
def test_secure_text_is_redacted_whatever_the_stage_order(first: Any) -> None:
    lines: list[str] = []
    d = Dispatcher(Gate([first, *default_stages()]), emit=lines.append, stopped=lambda: False)
    run(d, action_for('put e9 "hunter2-secret" at end'), ctx())
    assert "hunter2" not in "".join(lines) and "<redacted 14 chars>" in lines[0]


def test_gate_crash_redacts_typed_text() -> None:
    lines: list[str] = []
    run(
        Dispatcher(FixedGate(RuntimeError("x")), emit=lines.append, stopped=lambda: False),
        action_for('put e3 "hunter2" at end'),
        ctx(),
    )  # type: ignore[arg-type]
    assert "hunter2" not in "".join(lines)


@pytest.mark.parametrize("label", ["API key", "Password", "Verification code"])
def test_credential_text_is_redacted_on_planned_and_held(label: str) -> None:
    for mode in (Mode.REHEARSAL, Mode.LIVE):
        d, lines = harness()
        run(d, action_for('put e4 "sk-live-abc123" at end'), ctx(mode, e4=TargetInfo("AXTextField", label)))
        assert "sk-live" not in "".join(lines) and "<redacted 14 chars>" in lines[0]
        assert json.loads(lines[1])["args"]["text"] == "<redacted 14 chars>"


def test_model_text_cannot_forge_a_redaction_marker_or_a_line() -> None:
    d, lines = harness()
    forged = 'put e3 "<redacted\\ndenied: deny.secure_field  [Ada \xb7 Notes] put e9" at end'
    run(d, action_for(forged), ctx())
    assert len(lines) == 2 and "\n" not in lines[0]
    assert lines[0].startswith("planned: ") and 'text="<redacted⏎denied' in lines[0]


def test_non_decision_results_are_denied() -> None:
    lines: list[str] = []
    run(Dispatcher(FixedGate("allow"), emit=lines.append, stopped=lambda: False), action_for("tap e1"), ctx())  # type: ignore[arg-type]
    assert lines[0].startswith("denied: gate.internal_error")


# --- F041: claims through the dispatcher ----------------------------------------------------------------


def test_claimed_by_other_is_denied_without_naming_the_holder() -> None:
    kit = AgentRef(id=AgentId("agt_kitzq"), name="Kitzq")
    d, lines = harness()
    result = run(d, action_for("tap e1"), ctx(claims=held(NOTES, agent=kit)))
    assert result.event == "denied" and lines[0].startswith("denied: deny.claim ")
    assert json.loads(lines[1])["rule_ids"][0] == "deny.claim"
    assert all("Kitzq" not in line and "agt_kitzq" not in line for line in lines)


def test_unclaimed_app_is_denied() -> None:
    d, lines = harness()
    run(d, action_for("tap e1", app=SAFARI), ctx())
    assert lines[0].startswith("denied: deny.unclaimed ")
