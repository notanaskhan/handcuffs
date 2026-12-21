"""F062 (docs/sprints/F062.md § 1, Rev 2 R3/R5/R11, Rev 3): the undo journal on its own.

In memory, per agent; entries hold only what undo needs; `applied` only with a proven range; settled once.
"""

import re
import traceback
from pathlib import Path
from typing import get_args

import pytest

from hc.act import journal as journal_mod
from hc.act.journal import (
    APPLIED,
    NON_TEXT_OPS,
    NOT_APPLIED,
    PENDING,
    PER_AGENT_CAP,
    READ_BOUND,
    TEXT_OPS,
    UNCERTAIN,
    Entry,
    JournalRefused,
    UndoJournal,
)
from hc.wire.act import Args
from unit.act.journal_support import CANARY, FP, leaks, make_act, planted, utf16_len

ROOT = Path(__file__).parents[3]
ENTRY_FIELDS = {"action_id", "agent", "bundle_id", "pid", "fingerprint", "op", "new_text", "old_text",
                "location", "length", "status", "ts_ns"}  # fmt: skip


def test_an_insert_is_recorded_pending_with_everything_undo_needs() -> None:
    j = UndoJournal()
    entry = j.record(make_act(text=CANARY), 7)
    assert entry is not None and j.entries("agt_a") == (entry,)
    assert (entry.action_id, entry.agent, entry.bundle_id, entry.pid, entry.fingerprint, entry.op) == (
        "act_1", "agt_a", "com.apple.Notes", 4242, FP, "insert")  # fmt: skip
    assert entry.new_text == CANARY and entry.old_text is None
    assert (entry.location, entry.length, entry.status, entry.ts_ns) == (None, None, PENDING, 7)


@pytest.mark.parametrize("op", ["press", "keys", "scroll", "launch", "pick"])
def test_non_text_ops_are_not_journaled(op: str) -> None:
    j = UndoJournal()
    assert j.record(make_act(op=op), 1) is None and j.entries("agt_a") == ()


@pytest.mark.parametrize("op", ["set", "replace_range"])
def test_other_text_ops_are_journaled(op: str) -> None:
    entry = UndoJournal().record(make_act(op=op), 1)
    assert entry is not None and entry.op == op


def test_ops_classified() -> None:
    """T17: every wire op is either a text op or a non-text op; a new op must be classified."""
    ops = {get_args(member.model_fields["op"].annotation)[0] for member in get_args(get_args(Args)[0])}
    assert ops == TEXT_OPS | NON_TEXT_OPS, "Fix: classify the new act op in hc/act/journal.py (ADR 0048)"
    assert not TEXT_OPS & NON_TEXT_OPS


def test_entries_are_kept_per_agent() -> None:
    """T12 (journal half)."""
    j = UndoJournal()
    a = j.record(make_act(agent="agt_a", action_id="act_1"), 1)
    b = j.record(make_act(agent="agt_b", action_id="act_1"), 2)
    assert a is not None and b is not None and a.agent == "agt_a" and b.agent == "agt_b"
    assert j.entries("agt_a") == (a,) and j.entries("agt_b") == (b,) and j.entries("agt_c") == ()
    j.settle("agt_a", "act_1", NOT_APPLIED)
    assert j.entries("agt_b")[0].status == PENDING


def test_private_mode_refuses_another_app() -> None:
    j = UndoJournal(private_app="com.apple.Notes")
    assert j.private_app == "com.apple.Notes"
    assert j.record(make_act(bundle="com.apple.Notes"), 1) is not None
    with pytest.raises(JournalRefused) as caught:
        j.record(make_act(bundle="com.apple.Safari", action_id="act_2"), 2)
    assert str(caught.value) == "undo journal refused: private"
    assert [e.action_id for e in j.entries("agt_a")] == ["act_1"]


def test_private_mode_compares_bundle_ids_exactly() -> None:
    with pytest.raises(JournalRefused):
        UndoJournal(private_app="com.apple.Notes").record(make_act(bundle="com.apple.notes"), 1)


def test_text_over_the_wire_cap_is_refused() -> None:
    j = UndoJournal()
    act = make_act(text="x" * 2000)
    assert j.record(act, 1) is not None
    long = act.model_copy(update={"body": act.body.model_copy(update={
        "action_id": "act_2", "args": act.body.args.model_copy(update={"text": "x" * 2001})})})  # fmt: skip
    with pytest.raises(JournalRefused):
        j.record(long, 2)


def test_a_duplicate_action_id_is_refused() -> None:
    j = UndoJournal()
    j.record(make_act(), 1)
    with pytest.raises(JournalRefused):
        j.record(make_act(), 2)


def test_the_cap_evicts_the_oldest_settled_entry() -> None:
    """T15."""
    j = UndoJournal()
    for i in range(PER_AGENT_CAP + 1):
        j.record(make_act(action_id=f"act_{i}"), i)
        j.settle("agt_a", f"act_{i}", NOT_APPLIED)
    ids = [e.action_id for e in j.entries("agt_a")]
    assert len(ids) == PER_AGENT_CAP == 32 and ids[0] == "act_1" and ids[-1] == "act_32"


def test_a_pending_entry_survives_eviction() -> None:
    j = UndoJournal()
    j.record(make_act(action_id="act_p"), 0)  # oldest, still pending
    for i in range(PER_AGENT_CAP):
        j.record(make_act(action_id=f"act_{i}"), i + 1)
        j.settle("agt_a", f"act_{i}", NOT_APPLIED)
    ids = [e.action_id for e in j.entries("agt_a")]
    assert "act_p" in ids and "act_0" not in ids and len(ids) == PER_AGENT_CAP


def test_a_journal_full_of_pending_entries_refuses() -> None:
    """T33 (journal half): nothing can be evicted, so the next record fails closed."""
    j = UndoJournal()
    for i in range(PER_AGENT_CAP):
        j.record(make_act(action_id=f"act_{i}"), i)
    with pytest.raises(JournalRefused) as caught:
        j.record(make_act(action_id="act_x"), 99)
    assert str(caught.value) == "undo journal refused: full"


def test_applied_needs_a_proven_insert_range() -> None:
    """T6: 'más 😀' is 6 UTF-16 units."""
    j = UndoJournal()
    j.record(make_act(text="más 😀"), 1)
    entry = j.settle("agt_a", "act_1", APPLIED, (11, 6))
    assert entry is not None and (entry.status, entry.location, entry.length, entry.old_text) == (
        APPLIED, 11, 6, "")  # fmt: skip
    assert utf16_len("más 😀") == 6 != len("más 😀")


@pytest.mark.parametrize(
    "rng",
    [
        None,
        (11, 5),
        (11, 7),
        (-1, 6),
        (READ_BOUND + 1, 6),
        (True, 6),
        (11.0, 6),
        (11, "6"),
        "11,6",
        (1, 2, 3),
    ],
)
def test_applied_without_a_valid_range_is_uncertain(rng: object) -> None:
    """T5/T42 (journal half): the brain-side backstop (Rev 2 R11)."""
    j = UndoJournal()
    j.record(make_act(text="más 😀"), 1)
    entry = j.settle("agt_a", "act_1", APPLIED, rng)  # type: ignore[arg-type]
    assert entry is not None and entry.status == UNCERTAIN and entry.location is None
    assert j.range_rejected == 1


def test_the_location_bound_is_inclusive() -> None:
    j = UndoJournal()
    j.record(make_act(text="ab"), 1)
    assert j.settle("agt_a", "act_1", APPLIED, (READ_BOUND, 2)).status == APPLIED  # type: ignore[union-attr]


def test_a_range_on_a_set_entry_is_uncertain() -> None:
    """T43. F063 (Rev 2 V3): a replace_range (the undo's own act) settles applied without a range instead;
    tests/unit/act/test_journal_undo.py pins it."""
    j = UndoJournal()
    j.record(make_act(op="set", text="abc"), 1)
    assert j.settle("agt_a", "act_1", APPLIED, (0, 3)).status == UNCERTAIN  # type: ignore[union-attr]


def test_settle_happens_once_only_from_pending() -> None:
    """T34: a second settle never changes an entry."""
    j = UndoJournal()
    j.record(make_act(text="ab"), 1)
    j.settle("agt_a", "act_1", APPLIED, (0, 2))
    assert j.settle("agt_a", "act_1", NOT_APPLIED) is None and j.settle("agt_a", "act_1", UNCERTAIN) is None
    entry = j.entries("agt_a")[0]
    assert (entry.status, entry.location) == (APPLIED, 0) and j.settle_ignored == 2


def test_settle_for_an_unknown_or_foreign_id_changes_nothing() -> None:
    """T35."""
    j = UndoJournal()
    j.record(make_act(agent="agt_a"), 1)
    assert j.settle("agt_b", "act_1", NOT_APPLIED) is None and j.settle("agt_a", "act_9", NOT_APPLIED) is None
    assert j.entries("agt_a")[0].status == PENDING and j.entries("agt_b") == ()


def test_settle_after_clear_resurrects_nothing() -> None:
    """T36 and T16 (journal half)."""
    j = UndoJournal()
    j.record(make_act(), 1)
    j.clear()
    assert j.entries("agt_a") == () and j.settle("agt_a", "act_1", NOT_APPLIED) is None
    assert j.entries("agt_a") == () and not j.pending("agt_a", "act_1")


def test_an_unknown_settle_status_is_uncertain() -> None:
    j = UndoJournal()
    j.record(make_act(), 1)
    assert j.settle("agt_a", "act_1", "done").status == UNCERTAIN  # type: ignore[union-attr]


def test_entry_fields_pinned() -> None:
    """T14 / I7: keeps only what undo needs. Fix: don't add a field to Entry (ADR 0048 'only what undo
    needs'); the value, read-back, label and window title never belong in the journal."""
    assert set(Entry.__slots__) == ENTRY_FIELDS


def test_repr_str_and_errors_never_show_text() -> None:
    """T10 / I3 (unit half), with the positive control."""
    for blob in planted():
        assert leaks(blob), "the canary scanner must find every planted form"
    j = UndoJournal(private_app="com.apple.Notes")
    entry = j.record(make_act(text=CANARY), 1)
    assert entry is not None
    shown = [repr(entry), str(entry), repr(j), str(j), repr(j.entries("agt_a"))]
    settled = j.settle("agt_a", "act_1", APPLIED, (0, utf16_len(CANARY)))
    assert settled is not None and settled.old_text == ""
    shown += [repr(settled), str(settled)]
    try:
        j.record(make_act(text=CANARY, action_id="act_2", bundle="com.apple.Safari"), 2)
    except JournalRefused as err:
        shown.append("".join(traceback.format_exception(err)))
    assert all(leaks(s) == [] for s in shown), shown
    with_old = Entry(action_id="act_9", agent="agt_a", bundle_id="b", pid=1, fingerprint=FP,
                     op="replace_range", new_text="x", old_text=CANARY, location=None, length=None,
                     status=PENDING, ts_ns=1)  # fmt: skip
    assert leaks(repr(with_old)) == []  # M8b: old_text is hidden too


def test_read_bound_matches_the_client() -> None:
    """Rev 2 R11: the brain backstop mirrors ActExecutor.readBackMax."""
    swift = (ROOT / "app/Sources/HCClient/ActExecutor.swift").read_text(encoding="utf-8")
    found = re.search(r"static let readBackMax = ([0-9_]+)", swift)
    assert found is not None and int(found.group(1).replace("_", "")) == READ_BOUND == 20_000


def test_the_module_has_no_logger() -> None:
    assert not hasattr(journal_mod, "log") and not hasattr(journal_mod, "logging")
