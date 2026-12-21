"""F063 (docs/sprints/F063.md § 0.1, § 0.4, Rev 2 V3/V5): what the undo journal adds for the undo command.

- `candidate`: the agent's newest insert/set entry that isn't not_applied or undone (never a replace_range);
- `mark`: only from applied, to undone / uncertain / blocked; anything else is ignored and counted;
- P1: a keys act blocks every applied or pending entry of its app instance, before anything else, never
  refusing the keys act;
- the undo's own replace_range entry settles applied without a range and without touching the counters.
"""

import pytest

from hc.act.journal import (
    APPLIED,
    BLOCKED,
    NOT_APPLIED,
    PENDING,
    UNCERTAIN,
    UNDONE,
    UndoJournal,
)
from unit.act.journal_support import make_act


def applied(j: UndoJournal, action_id: str, *, text: str = "more", agent: str = "agt_a", pid: int = 4242,
            bundle: str = "com.apple.Notes", location: int = 3) -> None:  # fmt: skip
    j.record(make_act(text=text, action_id=action_id, agent=agent, pid=pid, bundle=bundle), 1)
    units = len(text.encode("utf-16-le")) // 2
    assert j.settle(agent, action_id, APPLIED, (location, units)) is not None


def status(j: UndoJournal, action_id: str, agent: str = "agt_a") -> str:
    [entry] = [e for e in j.entries(agent) if e.action_id == action_id]
    return entry.status


# --- candidate ----------------------------------------------------------------------------------------


def test_the_candidate_is_the_newest_applied_insert() -> None:
    j = UndoJournal()
    applied(j, "act_1")
    applied(j, "act_2")
    found = j.candidate("agt_a")
    assert found is not None and found.action_id == "act_2"


def test_not_applied_and_undone_entries_are_skipped() -> None:
    j = UndoJournal()
    applied(j, "act_1")
    applied(j, "act_2")
    j.record(make_act(action_id="act_3"), 1)
    j.settle("agt_a", "act_3", NOT_APPLIED)
    assert j.mark("agt_a", "act_2", UNDONE) is not None
    found = j.candidate("agt_a")
    assert found is not None and found.action_id == "act_1"


@pytest.mark.parametrize("newest", [PENDING, UNCERTAIN, BLOCKED, "set"])
def test_a_newer_entry_that_cannot_be_undone_stops_the_search(newest: str) -> None:
    j = UndoJournal()
    applied(j, "act_1")
    if newest == "set":
        j.record(make_act(op="set", action_id="act_2"), 1)
        j.settle("agt_a", "act_2", APPLIED)  # a set can't prove a range: uncertain
    else:
        j.record(make_act(action_id="act_2"), 1)
        if newest == UNCERTAIN:
            j.settle("agt_a", "act_2", UNCERTAIN)
        elif newest == BLOCKED:
            j.settle("agt_a", "act_2", APPLIED, (0, 4))
            j.record(make_act(op="keys", action_id="act_k"), 1)
    found = j.candidate("agt_a")
    assert found is not None and found.action_id == "act_2"


def test_replace_range_entries_are_never_candidates() -> None:
    j = UndoJournal()
    applied(j, "act_1")
    j.record(make_act(op="replace_range", action_id="act_u", text=""), 1)
    j.settle("agt_a", "act_u", APPLIED)
    found = j.candidate("agt_a")
    assert found is not None and found.action_id == "act_1"


def test_no_candidate_for_an_empty_journal_or_another_agent() -> None:
    j = UndoJournal()
    assert j.candidate("agt_a") is None
    applied(j, "act_1", agent="agt_b")
    assert j.candidate("agt_a") is None


# --- mark -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("to", [UNDONE, UNCERTAIN, BLOCKED])
def test_mark_moves_an_applied_entry(to: str) -> None:
    j = UndoJournal()
    applied(j, "act_1")
    marked = j.mark("agt_a", "act_1", to)
    assert marked is not None and marked.status == to and status(j, "act_1") == to


@pytest.mark.parametrize("start", [PENDING, NOT_APPLIED, UNCERTAIN, UNDONE, BLOCKED])
def test_mark_ignores_anything_not_applied(start: str) -> None:
    j = UndoJournal()
    j.record(make_act(action_id="act_1"), 1)
    if start == NOT_APPLIED or start == UNCERTAIN:
        j.settle("agt_a", "act_1", start)
    elif start in (UNDONE, BLOCKED):
        j.settle("agt_a", "act_1", APPLIED, (0, 4))
        j.mark("agt_a", "act_1", start)
    before = j.mark_ignored
    assert j.mark("agt_a", "act_1", UNDONE) is None
    assert j.mark_ignored == before + 1 and status(j, "act_1") == start


def test_mark_refuses_an_unknown_target_status_and_an_unknown_entry() -> None:
    j = UndoJournal()
    applied(j, "act_1")
    assert j.mark("agt_a", "act_1", APPLIED) is None
    assert j.mark("agt_a", "act_1", "gone") is None
    assert j.mark("agt_a", "act_9", UNDONE) is None
    assert j.mark_ignored == 3 and status(j, "act_1") == APPLIED


def test_find_returns_one_entry_by_action_id() -> None:
    j = UndoJournal()
    applied(j, "act_1")
    found = j.find("agt_a", "act_1")
    assert found is not None and found.status == APPLIED
    assert j.find("agt_a", "act_2") is None and j.find("agt_b", "act_1") is None


# --- P1: keys after an entry block its undo (Rev 2 V5) ----------------------------------------------------


def test_a_keys_act_blocks_every_applied_entry_of_its_app_instance() -> None:
    j = UndoJournal()
    applied(j, "act_1")
    applied(j, "act_2", agent="agt_b")
    assert j.record(make_act(op="keys", action_id="act_k"), 1) is None
    assert status(j, "act_1") == BLOCKED and status(j, "act_2", "agt_b") == BLOCKED


@pytest.mark.parametrize("other", [{"pid": 999}, {"bundle": "com.apple.TextEdit"}])
def test_a_keys_act_to_another_app_instance_blocks_nothing(other: dict[str, object]) -> None:
    j = UndoJournal()
    applied(j, "act_1")
    j.record(make_act(op="keys", action_id="act_k", **other), 1)  # type: ignore[arg-type]
    assert status(j, "act_1") == APPLIED


@pytest.mark.parametrize("op", ["press", "scroll", "pick", "launch"])
def test_other_non_text_acts_block_nothing(op: str) -> None:
    j = UndoJournal()
    applied(j, "act_1")
    j.record(make_act(op=op, action_id="act_x"), 1)
    assert status(j, "act_1") == APPLIED


def test_a_pending_entry_blocked_by_keys_settles_blocked() -> None:
    j = UndoJournal()
    j.record(make_act(action_id="act_1"), 1)
    j.record(make_act(op="keys", action_id="act_k"), 1)  # e.g. another agent's keys while act_1 is in flight
    settled = j.settle("agt_a", "act_1", APPLIED, (0, 4))
    assert settled is not None and settled.status == BLOCKED


@pytest.mark.parametrize("outcome", [NOT_APPLIED, UNCERTAIN])
def test_a_blocked_pending_entry_that_did_not_apply_settles_as_usual(outcome: str) -> None:
    j = UndoJournal()
    j.record(make_act(action_id="act_1"), 1)
    j.record(make_act(op="keys", action_id="act_k"), 1)
    settled = j.settle("agt_a", "act_1", outcome)
    assert settled is not None and settled.status == outcome


def test_keys_are_never_refused_and_still_block_under_a_private_latch() -> None:
    j = UndoJournal(private_app="com.apple.Notes")
    applied(j, "act_1")
    assert j.record(make_act(op="keys", action_id="act_k1", bundle="com.apple.TextEdit"), 1) is None
    assert status(j, "act_1") == APPLIED  # another app: nothing blocked, nothing refused
    assert j.record(make_act(op="keys", action_id="act_k2"), 1) is None
    assert status(j, "act_1") == BLOCKED


def test_clear_forgets_the_blocked_pending_ids() -> None:
    j = UndoJournal()
    j.record(make_act(action_id="act_1"), 1)
    j.record(make_act(op="keys", action_id="act_k"), 1)
    j.clear()
    j.record(make_act(action_id="act_1"), 1)
    settled = j.settle("agt_a", "act_1", APPLIED, (0, 4))
    assert settled is not None and settled.status == APPLIED


# --- the undo's own entry (Rev 2 V3, item 13) -----------------------------------------------------------


def test_a_verified_replace_range_settles_applied_without_touching_the_counters() -> None:
    j = UndoJournal()
    j.record(make_act(op="replace_range", action_id="act_u", text=""), 1)
    settled = j.settle("agt_a", "act_u", APPLIED)
    assert settled is not None and settled.status == APPLIED and settled.location is None
    assert (j.range_rejected, j.range_unexpected, j.settle_ignored) == (0, 0, 0)


def test_a_set_still_settles_uncertain() -> None:
    j = UndoJournal()
    j.record(make_act(op="set", action_id="act_s"), 1)
    settled = j.settle("agt_a", "act_s", APPLIED)
    assert settled is not None and settled.status == UNCERTAIN
