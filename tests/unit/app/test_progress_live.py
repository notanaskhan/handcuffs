"""F120 progress feed in a Live tree (contract § 0.5, T9): `acting` shows and counts planned; `held` shows
`asking` and counts a confirmation until an `acting` for the same action id (approved); an act `result` other
than verified/unverifiable and a not-sent `denied` count the step as denied, with no line; a bring result is
ignored. A Rehearsal feed keeps every Live record `internal` (unchanged)."""

import dataclasses
import json
from typing import Any

import pytest

from hc.app.progress import ProgressFeed
from hc.app.result import classify
from hc.app.task_messages import Progress
from unit.app.test_progress import TABLE, TID, FakeResolver, FakeSession, record


def live_feed(live: bool = True) -> tuple[ProgressFeed, list[Progress]]:
    sent: list[Progress] = []
    f = ProgressFeed(TID, sent.append, live=live)
    f.bind(FakeSession(FakeResolver(TABLE)))
    return f, sent


def act_record(event: str, action_id: str = "a1", **kw: Any) -> str:
    return record(event=event, action_id=action_id, would=None, **kw)


def result_record(status: str, action_id: str = "a1", reason: str | None = None) -> str:
    return json.dumps({"event": "result", "action_id": action_id, "agent": "agt_cli", "status": status,
                       "reason": reason, "act_us": 10})  # fmt: skip


def not_sent(action_id: str = "a1") -> str:
    return json.dumps({"event": "denied", "action_id": action_id, "agent": "agt_cli",
                       "rule_ids": ["gate.ticket_refused"], "outcome": "deny"})  # fmt: skip


def test_acting_shows_and_counts_planned() -> None:
    f, sent = live_feed()
    f(act_record("acting"))
    f(result_record("verified"))
    assert [(p.kind, p.label, p.step) for p in sent] == [("acting", "New Note", 1)]
    assert f.counts.planned == 1 and f.counts.internal == 0
    assert classify("turn", 0, f.counts, None) == ("done", None)


def test_unverifiable_is_still_done() -> None:
    f, _ = live_feed()
    f(act_record("acting"))
    f(result_record("unverifiable"))
    assert classify("turn", 0, f.counts, None) == ("done", None)


@pytest.mark.parametrize("status", ["failed", "refused", "no_answer", "stopped", "bogus"])
def test_a_result_that_did_not_happen_counts_denied(status: str) -> None:
    f, sent = live_feed()
    f(act_record("acting"))
    f(result_record(status, reason="focus_changed"))
    # chrome-typing (1.8): the acting step is sent again as failed (same number, verb and label): no check
    assert [p.kind for p in sent] == ["acting", "failed"] and f.counts.denied == 1
    assert sent[1] == dataclasses.replace(sent[0], kind="failed")
    assert classify("turn", 0, f.counts, None) == ("failed", "steps_failed")  # chrome-task: not a denial


def test_a_failed_result_is_sent_once_and_only_for_its_own_step() -> None:
    f, sent = live_feed()
    f(act_record("acting", "a1"))
    f(result_record("verified", "a1"))
    f(result_record("failed", "a1"))  # a second result for a settled act: counted, no second line
    f(result_record("failed", "a9"))  # never shown as acting: no line
    assert [p.kind for p in sent] == ["acting"]


def test_some_done_some_not_is_partial() -> None:
    f, _ = live_feed()
    f(act_record("acting", "a1"))
    f(result_record("verified", "a1"))
    f(act_record("acting", "a2"))
    f(result_record("failed", "a2"))
    # chrome-typing: the one that didn't go through failed in the app; it was not a gate denial
    assert classify("turn", 0, f.counts, None) == ("partial", "steps_failed")


def test_a_gate_denial_next_to_done_steps_is_still_partial_without_a_reason() -> None:
    f, _ = live_feed()
    f(act_record("acting", "a1"))
    f(result_record("verified", "a1"))
    f(not_sent())  # a not-sent act counts act_failed too; a gate-denied line does not
    f(act_record("denied", "a3"))
    assert classify("turn", 0, f.counts, None) == ("partial", None)


def test_a_not_sent_act_counts_denied_without_a_line() -> None:
    f, sent = live_feed()
    f(not_sent())
    assert sent == [] and f.counts.denied == 1 and f.counts.internal == 0


def test_held_asks_and_counts_a_confirmation_until_approved() -> None:
    f, sent = live_feed()
    f(act_record("held"))
    assert [p.kind for p in sent] == ["asking"] and f.counts.confirm == 1 and f.counts.planned == 0
    assert classify("turn", 0, f.counts, None, "no") == ("cancelled", "declined")  # F153: the card's ending
    f(act_record("acting"))  # the user approved: dispatch_confirmed made the act
    f(result_record("verified"))
    assert f.counts.confirm == 0 and f.counts.planned == 1
    assert classify("turn", 0, f.counts, None) == ("done", None)


def test_an_acting_for_another_id_does_not_clear_the_held_one() -> None:
    f, _ = live_feed()
    f(act_record("held", "a1"))
    f(act_record("acting", "a2"))
    assert f.counts.confirm == 1


def test_a_bring_forward_result_is_ignored() -> None:
    f, sent = live_feed()
    f(json.dumps({"event": "bring_forward_result", "action_id": "a1", "agent": "agt_cli", "status": "done"}))
    assert sent == [] and f.counts.internal == 0 and f.counts.denied == 0


@pytest.mark.parametrize("line", [act_record("acting"), act_record("held"), result_record("verified"),
                                  not_sent()])  # fmt: skip
def test_a_rehearsal_feed_keeps_live_records_internal(line: str) -> None:
    f, sent = live_feed(live=False)
    f(line)
    assert sent == [] and f.counts.planned == 0
    assert f.counts.internal == (1 if json.loads(line)["event"] in ("acting", "held") else 0)


def test_a_live_feed_still_shows_rehearsal_style_denials() -> None:
    f, sent = live_feed()
    f(record(event="denied", would=None, outcome="deny", rule_ids=["label.sends"], target="e8"))
    assert sent[0].kind == "denied" and f.counts.denied == 1


@pytest.mark.parametrize("event", ["acting", "held"])
def test_a_bring_forward_record_is_no_step_and_not_internal(event: str) -> None:
    """launch-live (human 2026-12-22, Cursor in front, Chrome came forward): the bring-forward's own
    dispatcher record (verb `bring_forward`) was counted `internal`, so the task ended "Something went
    wrong inside handcuffs". It is a focus move, not a step: nothing shown, nothing counted."""
    f, sent = live_feed()
    f(act_record(event, "b1", verb="bring_forward", target=None))
    f(json.dumps({"action_id": "b1", "agent": "agt_cli", "event": "bring_forward_result",
                  "focus_change": True, "reason": None, "return_us": 0, "status": "ok"}))  # fmt: skip
    f(act_record("acting"))
    f(result_record("verified"))
    assert [p.verb for p in sent] == ["tap"]
    assert f.counts.internal == 0 and f.counts.planned == 1 and f.counts.denied == 0
    assert classify("turn", 0, f.counts, None) == ("done", None)


def test_a_denied_bring_forward_is_never_done() -> None:
    """Security pass MEDIUM: a re-bring denied after a Yes leaves the approved step unrun: not `done`."""
    f, sent = live_feed()
    f(act_record("acting"))
    f(result_record("verified"))
    f(act_record("denied", "b1", verb="bring_forward", target=None))
    assert [p.verb for p in sent] == ["tap"]
    assert f.counts.internal == 0 and f.counts.denied == 1
    assert classify("turn", 0, f.counts, None) == ("partial", None)
