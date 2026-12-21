"""F063 (docs/sprints/F063.md § 0.1-0.2, Rev 2 V4/V12): the undo command's pure part, `hc.act.undo`.

pick → re-verify (bundle, pid, the fingerprint exactly once, a text role, not secure) → re-read (a complete
value must hold the typed text at the journaled range, UTF-16 units) → one `put … at range` Action.
"""

from typing import Any

import pytest

from hc.act import undo
from hc.act.journal import APPLIED, BLOCKED, NOT_APPLIED, PENDING, UNCERTAIN, UNDONE, UndoJournal
from hc.core.action import Action, Verb
from hc.core.ids import AgentId, TurnId
from hc.core.refs import AgentRef
from unit.act.journal_support import FP, make_act
from unit.session.run_support import element, observation

AGENT = AgentRef(id=AgentId("agt_a"), name="A")
TYPED = "more"
BEFORE = "milk"  # the field's text the agent typed after (location 4)


def journal_with(text: str = TYPED, location: int = 4, *, pid: int = 4242) -> UndoJournal:
    j = UndoJournal()
    j.record(make_act(text=text, action_id="act_1", pid=pid), 1)
    units = len(text.encode("utf-16-le", "surrogatepass")) // 2
    assert j.settle("agt_a", "act_1", APPLIED, (location, units)) is not None
    return j


def body(*, value: str | None = BEFORE + TYPED, role: str = "AXTextArea", fp: str = FP, pid: int = 4242,
         bundle: str = "com.apple.Notes", extra: list[dict[str, Any]] | None = None, secure: bool = False,
         truncated: bool = False) -> Any:  # fmt: skip
    field = element("e7", role, None, flags=("enabled", "editable", "focused"),
                    value=None if secure else value,
                    secure=secure, fp=fp)  # fmt: skip
    rows = [element("e1", "AXButton", "New Note"), field, *(extra or [])]
    msg = observation(elements=rows, truncated=truncated)
    app = msg.body.app.model_copy(update={"pid": pid, "bundle_id": bundle})
    return msg.body.model_copy(update={"app": app})


def plan(j: UndoJournal, b: Any) -> Action | undo.Refusal:
    picked = undo.pick(j, "agt_a")
    assert not isinstance(picked, undo.Refusal), picked
    return undo.plan(picked, b, agent=AGENT, app_name="Notes", turn=TurnId.new())


# --- pick -----------------------------------------------------------------------------------------------


def test_pick_returns_the_newest_applied_entry() -> None:
    picked = undo.pick(journal_with(), "agt_a")
    assert not isinstance(picked, undo.Refusal) and picked.action_id == "act_1"


@pytest.mark.parametrize(
    ("setup", "cause"),
    [
        ("empty", undo.NOTHING),
        ("not_applied", undo.NOTHING),
        ("undone", undo.NOTHING),
        ("pending", undo.UNSURE),
        ("uncertain", undo.UNSURE),
        ("set", undo.UNSURE),
        ("blocked", undo.BLOCKED_CAUSE),
    ],
)
def test_pick_refuses_with_a_fixed_cause(setup: str, cause: str) -> None:
    j = UndoJournal()
    if setup != "empty":
        j.record(make_act(action_id="act_1", op="set" if setup == "set" else "insert"), 1)
    if setup in ("not_applied", "uncertain"):
        j.settle("agt_a", "act_1", NOT_APPLIED if setup == "not_applied" else UNCERTAIN)
    elif setup == "set":
        j.settle("agt_a", "act_1", APPLIED)
    elif setup in ("undone", "blocked"):
        j.settle("agt_a", "act_1", APPLIED, (0, 4))
        j.mark("agt_a", "act_1", UNDONE if setup == "undone" else BLOCKED)
    assert undo.pick(j, "agt_a") == undo.Refusal(cause)
    assert setup != "pending" or j.entries("agt_a")[0].status == PENDING


# --- plan: re-verify -------------------------------------------------------------------------------------


def test_plan_builds_exactly_one_range_put() -> None:
    turn = TurnId.new()
    j = journal_with()
    picked = undo.pick(j, "agt_a")
    assert not isinstance(picked, undo.Refusal)
    action = undo.plan(picked, body(), agent=AGENT, app_name="Notes", turn=turn)
    assert isinstance(action, Action)
    assert action.verb is Verb.PUT and action.target == "e7" and action.agent == AGENT
    assert dict(action.args) == {"text": "", "at": "range", "location": 4, "length": 4, "expect": TYPED}
    assert action.app.bundle_id == "com.apple.Notes" and action.app.pid == 4242 and action.app.name == "Notes"
    assert action.turn == turn and action.line_no == 1 and str(action.id) != "act_1"


def test_the_row_is_found_by_fingerprint_never_by_ref() -> None:
    moved = element("e3", "AXTextArea", None, flags=("enabled", "editable"), value=BEFORE + TYPED, fp=FP)
    b = body(fp="fp_00000000000000c3", extra=[moved])  # e7 is now another field; ours is e3
    action = plan(journal_with(), b)
    assert isinstance(action, Action) and action.target == "e3"


@pytest.mark.parametrize("case", ["gone", "twice", "gone_truncated"])
def test_a_missing_or_twinned_field_is_field_gone(case: str) -> None:
    if case == "twice":
        twin = element("e9", "AXTextArea", None, flags=("enabled", "editable"), value=BEFORE + TYPED, fp=FP)
        b = body(extra=[twin])
    else:
        b = body(fp="fp_00000000000000c3", truncated=case == "gone_truncated")
    assert plan(journal_with(), b) == undo.Refusal(undo.FIELD_GONE)


@pytest.mark.parametrize("change", [{"pid": 4243}, {"bundle": "com.apple.TextEdit"}])
def test_another_app_instance_is_app_changed(change: dict[str, Any]) -> None:
    assert plan(journal_with(), body(**change)) == undo.Refusal(undo.APP_CHANGED)


@pytest.mark.parametrize("kw", [{"role": "AXButton"}, {"role": "AXStaticText"}, {"secure": True}])
def test_a_secure_field_or_a_non_text_role_is_field_gone(kw: dict[str, Any]) -> None:
    assert plan(journal_with(), body(**kw)) == undo.Refusal(undo.FIELD_GONE)


def test_another_agents_entry_is_never_planned_for_this_agent() -> None:
    j = journal_with()
    picked = undo.pick(j, "agt_a")
    assert not isinstance(picked, undo.Refusal)
    other = AgentRef(id=AgentId("agt_b"), name="B")
    assert undo.plan(picked, body(), agent=other, app_name="Notes", turn=TurnId.new()) == undo.Refusal(
        undo.NOTHING
    )


# --- plan: re-read ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["milkMORE", "milk", "mil", "more", "xmilkmore", ""])
def test_a_complete_value_without_the_typed_text_at_the_range_is_changed(value: str) -> None:
    assert plan(journal_with(), body(value=value)) == undo.Refusal(undo.CHANGED)


def test_text_after_the_range_doesnt_matter() -> None:
    assert isinstance(plan(journal_with(), body(value="milkmore and eggs")), Action)


def test_utf16_offsets_and_canonical_equivalence() -> None:
    typed = "é😀"  # precomposed é, then a surrogate pair: 3 UTF-16 units
    j = journal_with(text=typed, location=2)
    assert isinstance(plan(j, body(value="😀" + typed)), Action)  # the leading emoji is 2 units
    assert plan(journal_with(text=typed, location=2), body(value="😀é😀")) == undo.Refusal(undo.CHANGED)


@pytest.mark.parametrize("value", [None, "x" * undo.VALUE_CAP])
def test_an_unknown_or_possibly_capped_value_leaves_the_check_to_the_client(value: str | None) -> None:
    action = plan(journal_with(), body(value=value))
    assert isinstance(action, Action) and action.args["expect"] == TYPED


# --- recheck (Rev 2 V4) and settle (Rev 2 V3) -------------------------------------------------------------


def test_recheck_passes_for_the_same_newest_applied_entry() -> None:
    j = journal_with()
    picked = undo.pick(j, "agt_a")
    assert not isinstance(picked, undo.Refusal)
    assert undo.recheck(j, picked) is None


def test_recheck_sees_a_block_and_a_newer_entry() -> None:
    j = journal_with()
    picked = undo.pick(j, "agt_a")
    assert not isinstance(picked, undo.Refusal)
    j.record(make_act(text="x", action_id="act_2"), 1)
    j.settle("agt_a", "act_2", APPLIED, (8, 1))
    assert undo.recheck(j, picked) == undo.Refusal(undo.MOVED_ON)
    j2 = journal_with()
    picked2 = undo.pick(j2, "agt_a")
    assert not isinstance(picked2, undo.Refusal)
    j2.record(make_act(op="keys", action_id="act_k"), 1)
    assert undo.recheck(j2, picked2) == undo.Refusal(undo.BLOCKED_CAUSE)


@pytest.mark.parametrize(
    ("own", "target"),
    [
        (APPLIED, UNDONE),
        (UNCERTAIN, UNCERTAIN),
        (PENDING, UNCERTAIN),
        (NOT_APPLIED, APPLIED),
        (None, APPLIED),
    ],
)
def test_the_target_settles_from_the_undo_entrys_status(own: str | None, target: str) -> None:
    j = journal_with()
    picked = undo.pick(j, "agt_a")
    assert not isinstance(picked, undo.Refusal)
    undo.settle(j, picked, own)
    assert j.entries("agt_a")[0].status == target


def test_settle_never_moves_a_target_that_is_no_longer_applied() -> None:
    j = journal_with()
    picked = undo.pick(j, "agt_a")
    assert not isinstance(picked, undo.Refusal)
    j.record(make_act(op="keys", action_id="act_k"), 1)  # blocked while the undo was in flight
    undo.settle(j, picked, APPLIED)
    assert j.entries("agt_a")[0].status == BLOCKED


def test_own_status_reads_the_undo_acts_own_entry() -> None:
    j = journal_with()
    j.record(make_act(op="replace_range", action_id="act_u", text=""), 1)
    assert undo.own_status(j, "agt_a", "act_u") == PENDING
    j.settle("agt_a", "act_u", APPLIED)
    assert undo.own_status(j, "agt_a", "act_u") == APPLIED
    assert undo.own_status(j, "agt_a", "act_none") is None


def test_shown_characters_count_code_points() -> None:
    assert undo.shown_count("hé😀") == 3
