"""chrome-task: a planner `ask` in a Live app tree with no answer channel.

Before: the bar showed "Asking you before: ask you something" (a Live `held` record for a verb that is never
an input was read as a pending confirmation), then "Could not do it" with `planner_failed` (the
paused ask ends the turn with exit 11, which the result read as `planner_failed`). Now: no confirmation line
for a non-input verb the gate allowed, the result is `cancelled` / `needs_answer`, and it carries the question
(app channel 1.7 `result.question`, escaped and capped by the brain)."""

import json

import pytest

from hc.app import task_messages as tm
from hc.app.progress import Counts
from hc.app.result import classify
from hc.session import run_text
from unit.app.test_progress import record
from unit.app.test_progress_live import live_feed
from unit.app.test_task_messages import FIXTURES, result


def held(verb: str, text: str | None = None, *, outcome: str = "allow", action_id: str = "a1") -> str:
    args = {} if text is None else {"text": text}
    return record(event="held", action_id=action_id, verb=verb, target=None, args=args, outcome=outcome,
                  would=None)  # fmt: skip


def test_a_live_ask_is_not_shown_as_a_confirmation_and_keeps_its_question() -> None:
    f, sent = live_feed()
    f(held("ask", "Which tab should I use?"))
    assert [p.kind for p in sent] == []  # the question is the task's final line, not a step
    assert f.counts.ask == 1 and f.counts.confirm == 0
    assert f.counts.question == "Which tab should I use?"


@pytest.mark.parametrize("verb", ["say", "look", "find", "wait"])
def test_a_live_non_input_verb_the_gate_allowed_shows_as_doing(verb: str) -> None:
    f, sent = live_feed()
    f(held(verb, "x" if verb in ("say", "find") else None))
    assert [p.kind for p in sent] == ["acting"]
    assert f.counts.confirm == 0 and f.counts.planned == 0


def test_a_held_input_verb_still_asks() -> None:
    f, sent = live_feed()
    f(held("tap", outcome="confirm_must"))
    assert [p.kind for p in sent] == ["asking"] and f.counts.confirm == 1


def test_a_denied_ask_keeps_no_question() -> None:
    f, _ = live_feed()
    f(record(event="denied", verb="ask", target=None, args={"text": "secret?"}, outcome="deny", would=None,
             rule_ids=["hard_deny.x"]))  # fmt: skip
    assert f.counts.question is None


def test_the_question_is_escaped_and_capped() -> None:
    f, _ = live_feed()
    f(held("ask", 'Pick "A"‮ or B?' + "x" * 300))
    question = f.counts.question
    assert question is not None and len(question) <= tm.QUESTION_MAX
    assert "‮" not in question and question.startswith('Pick \\"A\\"')


def test_a_paused_ask_is_cancelled_needs_answer_not_planner_failed() -> None:
    counts = Counts(ask=1, question="Which one?")
    assert classify("turn", run_text.EXIT_TURN, counts, None) == ("cancelled", "needs_answer")
    assert classify("turn", run_text.EXIT_TURN, Counts(), None) == (
        "failed",
        "gave_up",
    )  # interact: never planner_failed


def test_the_result_carries_the_question_as_the_fixture_bytes() -> None:
    name = "valid/result_needs_answer_question.json"
    fields = dict(json.loads((FIXTURES / name).read_text())["body"])
    assert tm.encode_result(tm.Result(**fields)) == (FIXTURES / name).read_bytes()  # type: ignore[arg-type]


def test_a_result_without_a_question_has_no_key() -> None:
    encoded = tm.encode_result(result(outcome="cancelled", reason="needs_answer"))
    assert b"question" not in encoded


@pytest.mark.parametrize(
    "bad",
    [{"question": "", "outcome": "cancelled", "reason": "needs_answer"},
     {"question": "x" * 201, "outcome": "cancelled", "reason": "needs_answer"},
     {"question": "a\nb", "outcome": "cancelled", "reason": "needs_answer"},
     {"question": "a‮b", "outcome": "cancelled", "reason": "needs_answer"},
     {"question": "why?", "outcome": "failed", "reason": "gave_up"},
     {"question": "why?", "outcome": "cancelled", "reason": "declined"}],
)  # fmt: skip
def test_a_bad_question_is_never_encoded(bad: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        tm.encode_result(result(**bad))


QUESTION_FIXTURES = sorted(p.name for p in (FIXTURES / "invalid").glob("result_question_*.json"))


@pytest.mark.parametrize("name", QUESTION_FIXTURES)
def test_the_invalid_question_fixtures_are_refused_by_the_schema(name: str) -> None:
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((FIXTURES.parent / "app-channel.schema.json").read_text())
    message = json.loads((FIXTURES / "invalid" / name).read_text())
    assert not jsonschema.Draft202012Validator(schema).is_valid(message)
    assert jsonschema.Draft202012Validator(schema).is_valid(
        json.loads((FIXTURES / "valid/result_needs_answer_question.json").read_text())
    )


@pytest.mark.parametrize("name", ["result_launch_failed_app", "result_steps_failed"])
def test_the_failed_step_results_encode_to_the_fixture_bytes(name: str) -> None:
    path = FIXTURES / f"valid/{name}.json"
    fields = dict(json.loads(path.read_text())["body"])
    assert tm.encode_result(tm.Result(**fields)) == path.read_bytes()  # type: ignore[arg-type]


BAD_NAMES = [{"app_name": "Chrome", "outcome": "failed", "reason": "all_denied"},
             {"app_name": "", "outcome": "failed", "reason": "launch_failed"},
             {"app_name": "x" * 81, "outcome": "failed", "reason": "launch_failed"}]  # fmt: skip


@pytest.mark.parametrize("bad", BAD_NAMES)
def test_a_bad_app_name_is_never_encoded(bad: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        tm.encode_result(result(**bad))
