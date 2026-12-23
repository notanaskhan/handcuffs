"""F092 test step 1 (parsers): each template accepts exactly its own answers, strictly."""

import pytest

from hc.decide.answers import (
    ANSWERS,
    DEFAULTS,
    MAX_OUTPUT_CHARS,
    SPAN_NAMES,
    TEMPLATE_ADDRESSED,
    TEMPLATE_GRANT,
    TEMPLATE_PLAN_STALE,
    TEMPLATE_RETURN,
    TEMPLATE_RISK,
    TEMPLATE_STEP_DONE,
    MalformedAnswer,
    accept,
    parse_for,
)
from hc.decide.check import parse_answer
from hc.decide.verdict import DecisionAnswer
from hc.telemetry.timing import OUTCOMES, SPANS

VALUES = {
    TEMPLATE_RISK: {"no_risk", "ask", "deny"},
    TEMPLATE_ADDRESSED: {"yes", "no", "unsure"},
    TEMPLATE_STEP_DONE: {"done", "not_done", "unsure"},
    TEMPLATE_PLAN_STALE: {"fresh", "stale", "unsure"},
    TEMPLATE_GRANT: {"yes", "no", "unsure"},  # music-fixes
    TEMPLATE_RETURN: {"search", "send", "unsure"},  # return-smart
}


def test_the_four_templates_and_their_exact_answer_sets() -> None:
    assert {t: {a.value for a in kind} for t, kind in ANSWERS.items()} == VALUES


def test_each_fail_closed_default() -> None:
    assert {t: d.value for t, d in DEFAULTS.items()} == {
        TEMPLATE_RISK: "ask", TEMPLATE_ADDRESSED: "unsure", TEMPLATE_STEP_DONE: "unsure",
        TEMPLATE_PLAN_STALE: "stale", TEMPLATE_GRANT: "yes", TEMPLATE_RETURN: "send",
    }  # fmt: skip


@pytest.mark.parametrize("template", sorted(VALUES))
def test_every_valid_value_parses_and_trims(template: str) -> None:
    for value in VALUES[template]:
        assert parse_for(template, value).value == value
        assert parse_for(template, f"  {value}\n").value == value


@pytest.mark.parametrize("template", sorted(VALUES))
def test_another_templates_answers_are_malformed(template: str) -> None:
    others = set().union(*(v for t, v in VALUES.items() if t != template)) - VALUES[template]
    for value in others:
        with pytest.raises(MalformedAnswer):
            parse_for(template, value)


@pytest.mark.parametrize("template", sorted(VALUES))
@pytest.mark.parametrize("text", ["", " ", "DONE", "Yes", "yes no", "yes\nno", '{"answer": "yes"}', "x" * 33,
                                  "unsure.", "`yes`", "no_risk no_risk", "fresh​"])  # fmt: skip
def test_malformed_text(template: str, text: str) -> None:
    with pytest.raises(MalformedAnswer):
        parse_for(template, text)


@pytest.mark.parametrize("raw", [None, 1, True, b"yes", ["yes"]])
def test_only_plain_strings_parse(raw: object) -> None:
    with pytest.raises(MalformedAnswer):
        parse_for(TEMPLATE_ADDRESSED, raw)


def test_a_str_subclass_is_malformed() -> None:
    class Sneaky(str):
        pass

    with pytest.raises(MalformedAnswer):
        parse_for(TEMPLATE_STEP_DONE, Sneaky("done"))


def test_accept_takes_only_the_templates_own_enum() -> None:
    assert accept(TEMPLATE_RISK, DecisionAnswer.ASK) is DecisionAnswer.ASK
    for template in (TEMPLATE_ADDRESSED, TEMPLATE_STEP_DONE, TEMPLATE_PLAN_STALE):
        with pytest.raises(MalformedAnswer):
            accept(template, DecisionAnswer.ASK)


def test_an_unknown_template_is_refused() -> None:
    with pytest.raises(ValueError, match="template"):
        parse_for("risk.v2", "ask")


def test_the_cap_and_the_f046_risk_parser_are_unchanged() -> None:
    assert MAX_OUTPUT_CHARS == 32
    assert parse_answer("no_risk") is DecisionAnswer.NO_RISK
    with pytest.raises(MalformedAnswer):
        parse_answer("yes")


def test_telemetry_knows_every_span_and_outcome() -> None:
    assert set(SPAN_NAMES.values()) <= SPANS
    answers = set().union(*VALUES.values())
    assert answers | {"timeout", "malformed", "error", "heuristic", "offline"} <= OUTCOMES
