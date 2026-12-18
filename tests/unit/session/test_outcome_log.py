"""F061 T5-T8 (docs/sprints/F061.md § 1 D7-D8, Rev 2 § 11.4, 11.9): the per-session outcome log, its per-app
counters and the run summary. In memory only; ids, verbs and closed enums only."""

import dataclasses
import json
from enum import StrEnum

from hc.core.action import Verb
from hc.session.outcome import Cause, Effect, Kind, StepOutcome
from hc.session.outcome_log import Judged, OutcomeLog, StepRecord, summary_lines

A, B = "agt_cli", "agt_other"
NOTES, MAIL = "com.apple.Notes", "com.apple.mail"
TAG = "[cli · Notes]"

OUTCOMES = {
    "checked": (StepOutcome(Kind.VERIFIED, None, Effect.CHANGED), Judged.CHECKED),
    "failed": (StepOutcome(Kind.FAILED, Cause.NO_EFFECT, Effect.MAYBE), Judged.NOT_DONE),
    "unverified": (StepOutcome(Kind.UNVERIFIABLE, None, Effect.MAYBE), Judged.UNVERIFIED),
    "no_answer": (StepOutcome(Kind.UNVERIFIABLE, Cause.NO_ANSWER, Effect.MAYBE), Judged.UNVERIFIED),
    "judged": (StepOutcome(Kind.UNVERIFIABLE, None, Effect.MAYBE), Judged.JUDGED_DONE),
    "keys": (StepOutcome(Kind.UNVERIFIABLE, Cause.NO_READBACK, Effect.MAYBE), Judged.UNVERIFIED),
    "refused": (StepOutcome(Kind.REFUSED, Cause.STALE, Effect.NONE), Judged.REFUSED),
}
_n = iter(range(1, 10_000))


def rec(name: str, agent: str = A, app: str = NOTES) -> StepRecord:
    outcome, judged = OUTCOMES[name]
    verb = Verb.KEYS if name == "keys" else Verb.TAP
    source = "model" if judged is Judged.JUDGED_DONE else None
    return StepRecord(action_id=f"act_{next(_n):024x}", agent=agent, app=app, verb=verb, outcome=outcome,
                      judged=judged, judged_source=source)  # fmt: skip


def log_of(*names: str, agent: str = A, app: str = NOTES) -> OutcomeLog:
    log = OutcomeLog()
    log.begin_run()
    for name in names:
        log.record(rec(name, agent, app))
    return log


# --- T5: counters per (agent, bundle) ----------------------------------------------------------------------


def test_counters_are_per_agent_and_app() -> None:
    log = OutcomeLog()
    log.begin_run()
    for name, agent, app in [("failed", A, NOTES), ("failed", A, NOTES), ("checked", A, MAIL),
                             ("unverified", B, NOTES), ("refused", A, NOTES)]:  # fmt: skip
        log.record(rec(name, agent, app))
    assert log.counts(A, NOTES) == {"failed": 2, "refused": 1}
    assert log.counts(A, MAIL) == {"verified": 1}
    assert log.counts(B, NOTES) == {"unverifiable": 1}
    assert log.counts(B, MAIL) == {}


def test_a_duplicate_action_id_is_recorded_once() -> None:
    log = OutcomeLog()
    log.begin_run()
    one = rec("failed")
    log.record(one)
    log.record(one)
    assert log.counts(A, NOTES) == {"failed": 1} and len(log.run_records(A)) == 1


# --- T6: consecutive failures ------------------------------------------------------------------------------


def test_consecutive_counts_failures_and_resets_only_on_checked() -> None:
    assert log_of("failed", "keys", "failed").consecutive(A, NOTES) == 2
    assert log_of("failed", "checked").consecutive(A, NOTES) == 0
    assert log_of("no_answer", "failed").consecutive(A, NOTES) == 2
    assert log_of("failed", "refused", "unverified").consecutive(A, NOTES) == 2
    assert log_of("keys", "keys").consecutive(A, NOTES) == 0
    assert log_of("failed", "judged").consecutive(A, NOTES) == 2  # judged done is not checked
    log = log_of("failed")
    log.record(rec("failed", B))
    assert log.consecutive(A, NOTES) == 1 and log.consecutive(A, MAIL) == 0


# --- T7: the summary line and record -----------------------------------------------------------------------


def test_summary_line_and_record_golden() -> None:
    log = log_of("checked", "checked", "judged", "unverified", "keys", "failed", "refused")
    human, record = summary_lines(log, A, TAG)
    assert human == (f"{TAG} steps: 2 checked; 1 judged done (not checked); 1 couldn't check; "
                     "1 sent, not checked; 1 not done; 1 refused")  # fmt: skip
    data = json.loads(record)
    assert data == {"event": "summary", "agent": A, "checked": 2, "judged_done": 1, "unverified": 1,
                    "sent_not_checked": 1, "not_done": 1, "refused": 1,
                    "apps": {NOTES: {"verified": 2, "unverifiable": 3, "failed": 1,
                                     "refused": 1}}}  # fmt: skip


def test_zero_categories_are_omitted_and_done_is_never_claimed() -> None:
    human, _ = summary_lines(log_of("judged", "unverified"), A, TAG)
    assert human == f"{TAG} steps: 1 judged done (not checked); 1 couldn't check"
    for names in (("judged",), ("failed",), ("keys", "unverified"), ("judged", "judged")):
        line, record = summary_lines(log_of(*names), A, TAG)
        rest = line.replace("judged done (not checked)", "").replace("not done", "")
        assert "done" not in rest and "checked;" not in rest.replace("not checked;", "")
        assert json.loads(record)["checked"] == 0  # judged done never counts as checked (M7)


def test_no_summary_without_records_or_for_another_agent() -> None:
    assert summary_lines(OutcomeLog(), A, TAG) is None
    assert summary_lines(log_of("failed", agent=B), A, TAG) is None


def test_the_summary_covers_this_run_only_and_counters_stay() -> None:
    log = log_of("failed")
    log.begin_run()
    assert summary_lines(log, A, TAG) is None
    assert log.counts(A, NOTES) == {"failed": 1} and log.consecutive(A, NOTES) == 1


def test_the_summary_prints_once_per_run() -> None:
    log = log_of("failed")
    assert log.take_summary_turn() is True
    assert log.take_summary_turn() is False
    log.begin_run()
    assert log.take_summary_turn() is True


# --- T8: records hold ids and enums only -------------------------------------------------------------------


def test_record_fields_are_ids_and_enums_only() -> None:
    types = {f.name: f.type for f in dataclasses.fields(StepRecord)}
    assert set(types) == {"action_id", "agent", "app", "verb", "outcome", "judged", "judged_source"}
    record = rec("judged")
    for name in ("action_id", "agent", "app"):
        assert type(getattr(record, name)) is str
    assert isinstance(record.verb, StrEnum) and isinstance(record.judged, StrEnum)
    assert record.judged_source in (None, "heuristic", "model", "default")
