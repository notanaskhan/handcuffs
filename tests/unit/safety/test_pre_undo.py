"""F062 REQUIRED item (a) (docs/sprints/F062.md § 4, Rev 2 R4/R14): Live typing only in the practice app
until undo (F063) exists.

PreUndoTypingStage denies, in Live only, a `put` and a text-editing `keys` (keys:type:/keys:delete: reasons)
whose app isn't exactly in PRE_UNDO_LIVE_APPS. Rehearsal is unchanged except for a fixed suffix on the
`planned:` line. F063 deletes the stage and these tests.
"""

import asyncio
import dataclasses
import json
from pathlib import Path

import pytest

from hc.act.dispatcher import PRE_UNDO_NOTE, PRE_UNDO_REHEARSAL_NOTE, Dispatcher
from hc.core.action import Action, Verb
from hc.core.ids import ActionId
from hc.core.refs import AppRef
from hc.safety.gate import Gate, Mode, Outcome
from hc.safety.intent import DELETE_KEYS, TYPE_KEYS, TargetInfo
from hc.safety.pre_undo import PRE_UNDO_LIVE_APPS, RULE, PreUndoTypingStage
from hc.safety.scope import ScopeStage
from hc.safety.stages import default_stages
from unit.act.test_dispatcher import AGENT, NOTES, action_for, ctx, held
from unit.safety.gate_support import AGENT as GATE_AGENT
from unit.safety.gate_support import ctx as gate_ctx
from unit.session.step_support import ROWS, play
from unit.session.verify_support import FIELD as FIELD_ROW
from unit.session.verify_support import rig

ROOT = Path(__file__).parents[3]
FIXTURE = AppRef(bundle_id="dev.hcfixture.FixtureApp", pid=12, name="FixtureApp")
FIELD = TargetInfo("AXTextArea", "Notes body")


def stage_outcome(verb: Verb, app: AppRef, mode: Mode = Mode.LIVE, **args: str | int) -> Outcome:
    target = "e1" if verb is Verb.PUT else None
    a = Action(id=ActionId.new(), agent=GATE_AGENT, app=app, verb=verb, target=target, args=args)
    result = PreUndoTypingStage()(a, gate_ctx(mode, focus=FIELD, e1=FIELD))
    if result.outcome is Outcome.DENY:
        assert result.rule_ids == (RULE,) and RULE == "deny.live_typing_no_undo"
    return result.outcome


def test_the_allow_list_is_exactly_the_fixture_app() -> None:
    assert frozenset({"dev.hcfixture.FixtureApp"}) == PRE_UNDO_LIVE_APPS
    assert TYPE_KEYS == "keys:type:" and DELETE_KEYS == "keys:delete:"


@pytest.mark.parametrize(
    ("verb", "app", "args", "expected"),
    [
        (Verb.PUT, NOTES, {"text": "x", "at": "end"}, Outcome.DENY),
        (Verb.PUT, NOTES, {"text": "x", "at": "replace"}, Outcome.DENY),
        (Verb.PUT, FIXTURE, {"text": "x", "at": "end"}, Outcome.ALLOW),
        (Verb.KEYS, NOTES, {"combo": "cmd+v"}, Outcome.DENY),
        (Verb.KEYS, NOTES, {"combo": "delete"}, Outcome.DENY),
        (Verb.KEYS, NOTES, {"combo": "cmd+x"}, Outcome.DENY),
        (Verb.KEYS, NOTES, {"combo": "cmd+n"}, Outcome.ALLOW),
        (Verb.KEYS, NOTES, {"combo": "escape"}, Outcome.ALLOW),
        (Verb.KEYS, FIXTURE, {"combo": "cmd+v"}, Outcome.ALLOW),
        (Verb.TAP, NOTES, {}, Outcome.ALLOW),
    ],
)
def test_live_typing_outside_the_fixture_app_is_denied(verb: Verb, app: AppRef, args: dict[str, str],
                                                       expected: Outcome) -> None:  # fmt: skip
    """T24 (with Rev 2 R4's keys rows)."""
    assert stage_outcome(verb, app, **args) is expected


@pytest.mark.parametrize("bundle", ["dev.hcfixture.FixtureAppX", "dev.hcfixture.fixtureapp",
                                    "xdev.hcfixture.FixtureApp", "dev.hcfixture.ElectronLike"])  # fmt: skip
def test_the_allow_list_compares_exactly(bundle: str) -> None:
    """T24: no prefix, no case folding (kills M19)."""
    app = AppRef(bundle_id=bundle, pid=13, name="X")
    assert stage_outcome(Verb.PUT, app, text="x", at="end") is Outcome.DENY


@pytest.mark.parametrize(
    ("verb", "args"), [(Verb.PUT, {"text": "x", "at": "end"}), (Verb.KEYS, {"combo": "cmd+v"})]
)
def test_rehearsal_is_untouched_by_the_stage(verb: Verb, args: dict[str, str]) -> None:
    """T24 (kills M20): Live only."""
    assert stage_outcome(verb, NOTES, Mode.REHEARSAL, **args) is Outcome.ALLOW


def test_stage_present() -> None:
    """T26: in default_stages(), in S-2 group 2 right after scope. F063 deletes this test with the stage."""
    names = [type(s).__name__ for s in default_stages()]
    assert "PreUndoTypingStage" in names
    assert names.index("PreUndoTypingStage") == names.index(ScopeStage.__name__) + 1


def harness() -> tuple[Dispatcher, list[str]]:
    lines: list[str] = []
    return Dispatcher(Gate(default_stages()), emit=lines.append, stopped=lambda: False), lines


def test_the_live_deny_line_is_exact() -> None:
    """T44 (R14): the fixed persona-free note; the record carries the rule id and no note text."""
    d, lines = harness()
    done = asyncio.run(d.dispatch(action_for('put e3 "Groceries" at end'), ctx(Mode.LIVE)))
    assert done.event == "denied"
    human, record = lines
    assert human == (
        f'denied: {RULE}  [Ada · Notes] put e3 "Title" at="end" text="Groceries"  {PRE_UNDO_NOTE}'
    )
    assert PRE_UNDO_NOTE == "(Live typing only works in the practice app until undo is ready)"
    parsed = json.loads(record)
    assert parsed["rule_ids"][0] == RULE and "practice app" not in record


def test_the_rehearsal_suffix_is_exact() -> None:
    """T45: present for Notes, absent for FixtureApp and for non-typing actions."""
    d, lines = harness()
    asyncio.run(d.dispatch(action_for('put e3 "Groceries" at end'), ctx()))
    planned = 'planned: [Ada · Notes] put e3 "Title" at="end" text="Groceries"  (would do)'
    assert lines[0] == f"{planned}  {PRE_UNDO_REHEARSAL_NOTE}"
    assert PRE_UNDO_REHEARSAL_NOTE == "(Live: blocked until undo is ready)"
    lines.clear()
    asyncio.run(d.dispatch(action_for("tap e1"), ctx()))
    assert PRE_UNDO_REHEARSAL_NOTE not in lines[0]
    lines.clear()
    claims = held(NOTES, FIXTURE, agent=AGENT)
    fixture_ctx = dataclasses.replace(ctx(claims=claims), allowed_apps=(NOTES, FIXTURE))
    asyncio.run(d.dispatch(action_for('put e3 "Groceries" at end', app=FIXTURE), fixture_ctx))
    assert lines[0].startswith("planned:") and PRE_UNDO_REHEARSAL_NOTE not in lines[0]


def test_the_notes_are_persona_free() -> None:
    """T46: neither string passes through agents or prompts."""
    for package in ("agents", "prompts"):
        for path in (ROOT / "brain/hc" / package).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            assert "undo is ready" not in text and "practice app" not in text, path


@pytest.mark.asyncio
@pytest.mark.parametrize("line", ['put e2 "milk"', "keys cmd+v", 'put e2 "a\\nb"'])
async def test_a_live_session_never_sends_typing_into_notes(line: str) -> None:
    """T25 (F048 action paths, planner path; the confirm path is the newline row): the real Session, Gate,
    Dispatcher and ActSender, armed Live on Notes: denied with the fixed line, no card, zero acts."""
    run = rig([("verified", None)], rows=[*ROWS, FIELD_ROW])
    done = await play(run, [line])
    assert run.link.act_messages() == []
    assert any(h.startswith(f"denied: {RULE}") and h.endswith(PRE_UNDO_NOTE) for h in done.humans())
    assert not any("approve" in h.lower() for h in done.humans())
