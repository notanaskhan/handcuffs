"""interact (human 2026-12-22): read-only verbs are never "not allowed"; a step the app moved on from is
"couldn't", not "not allowed"; and the result's reason comes from what actually happened (app channel
1.10)."""

from typing import Any

import pytest

from hc.app.progress import Counts
from hc.app.result import classify
from hc.lang.parser import Command, parse_line
from hc.session import run_text
from unit.app.test_progress import feed, record


@pytest.mark.parametrize("verb", ["look", "find", "wait", "say"])
def test_a_refused_read_is_never_shown_or_counted(verb: str) -> None:
    f, sent = feed()
    f(
        record(
            event="denied", verb=verb, target=None, outcome="deny", would=None, rule_ids=["deny.focus_moved"]
        )
    )
    assert sent == [] and f.counts == Counts()


@pytest.mark.parametrize("rule", ["deny.focus_moved", "deny.stale_target", "deny.plan_stale", "deny.no_focus",
                                  "deny.recheck_failed"])  # fmt: skip
def test_a_step_the_app_moved_on_from_is_failed_not_denied(rule: str) -> None:
    f, sent = feed()
    f(record(event="denied", verb="put", target="e7", outcome="deny", would=None, rule_ids=[rule]))
    assert [p.kind for p in sent] == ["failed"]
    assert f.counts.act_failed == 1 and f.counts.denied == 1 and f.counts.planned == 0


def test_a_gate_denial_is_still_not_allowed() -> None:
    f, sent = feed()
    f(record(event="denied", verb="tap", target="e8", outcome="deny", would=None, rule_ids=["label.sends"]))
    assert [p.kind for p in sent] == ["denied"] and f.counts.act_failed == 0


TAG = "[A · Notes]"
NOTES: dict[str, tuple[list[str], str]] = {
    "cut off, nothing ran": ([f"{TAG} {run_text.DISCARD_TRUNCATED}"], "reply_cut_off"),
    "cut off after lines ran": (
        [f"{TAG} {run_text.ended_after('provider', 2)}",
         run_text.turn_end_record("agt_cli", "trn_x", "provider", 2)], "reply_cut_off"),
    "refused by the provider": ([f"{TAG} {run_text.DISCARD_REFUSED}"], "reply_cut_off"),
    "unreadable lines": ([run_text.parse_error(TAG, 1, "unknown verb", "Sure, I'll")], "reply_unreadable"),
    "prose only": ([run_text.skipped_lines(TAG, 3)], "reply_unreadable"),
    "something else": ([f"{TAG} the app changed while waiting"], "gave_up"),
    "an internal stop is not the model": ([f"{TAG} {run_text.INTERNAL}"], "gave_up"),
}  # fmt: skip


@pytest.mark.parametrize("name", sorted(NOTES))
def test_a_discarded_turn_says_why(name: str) -> None:
    lines, reason = NOTES[name]
    f, _ = feed()
    for line in lines:
        f.note(line)
    assert classify("turn", run_text.EXIT_TURN, f.counts, None) == ("failed", reason)


def test_never_planner_failed_for_a_discarded_turn() -> None:
    for counts in (Counts(), Counts(planned=3), Counts(unreadable=1, planned=2)):
        assert classify("turn", run_text.EXIT_TURN, counts, None)[1] != "planner_failed"


def test_unreadable_lines_with_steps_that_ran_is_not_unreadable() -> None:
    # three steps went through, then the reply had a bad line: the app says what worked
    assert classify("turn", run_text.EXIT_TURN, Counts(planned=3, unreadable=1), None) == (
        "failed",
        "gave_up",
    )


@pytest.mark.parametrize(("counts", "reason"), [
    (Counts(unreadable=2), "reply_unreadable"), (Counts(cut_off=1), "reply_cut_off"),
    (Counts(), "nothing_planned"),
])  # fmt: skip
def test_nothing_planned_at_code_0_says_why(counts: Counts, reason: str) -> None:
    assert classify("turn", 0, counts, None) == ("failed", reason)


def test_note_never_sends_and_ignores_foreign_lines() -> None:
    f, sent = feed()
    for line in ("hello", "{not json", '{"event":"turn_end","end":"closed"}', "", 7):
        f.note(line)  # type: ignore[arg-type]
    assert sent == [] and f.counts == Counts()


@pytest.mark.parametrize(("line", "text", "at"), [
    ('put focus "opus"', "opus", "end"), ('put focus "x" at start', "x", "start"),
    ('put focus "" replace', "", "replace"),
])  # fmt: skip
def test_put_focus_parses_to_a_put_with_no_target(line: str, text: str, at: str) -> None:
    got: Any = parse_line(line, 1)
    assert isinstance(got, Command) and got.target is None and dict(got.args) == {"text": text, "at": at}


@pytest.mark.parametrize("line", ['put "focus" "x"', 'put focused "x"', 'put Focus "x"', "put focus"])
def test_only_the_bare_word_focus_means_focus(line: str) -> None:
    assert not isinstance(parse_line(line, 1), Command)
