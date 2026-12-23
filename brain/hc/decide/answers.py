"""The decision templates (F092, ADR 0018; grant.v1 since music-fixes; return.v1 since return-smart, ADR 0071)
and their closed answer sets.

Each template has exactly one answer set. A model's output is parsed strictly against the set of the
template it was asked: at most MAX_OUTPUT_CHARS characters, and the whole trimmed text is exactly one of that
set's values (case-sensitive), so an answer from another template (`yes` to the risk question) is malformed.
`DEFAULTS` holds each template's fail-closed answer, used when no valid definite answer exists.
"""

from enum import StrEnum

from hc.decide.verdict import DecisionAnswer

TEMPLATE_RISK = "risk.v1"
TEMPLATE_ADDRESSED = "addressed.v1"
TEMPLATE_STEP_DONE = "step_done.v1"
TEMPLATE_PLAN_STALE = "plan_stale.v1"
TEMPLATE_GRANT = "grant.v1"  # does pressing this control in a real dialog grant, install or authorise?
TEMPLATE_RETURN = "return.v1"  # does Return in this field only search, or may it send or change something?
MAX_OUTPUT_CHARS = 32


class AddressedAnswer(StrEnum):
    YES = "yes"
    NO = "no"
    UNSURE = "unsure"


class StepAnswer(StrEnum):
    DONE = "done"
    NOT_DONE = "not_done"
    UNSURE = "unsure"


class GrantAnswer(StrEnum):
    YES = "yes"
    NO = "no"
    UNSURE = "unsure"


class ReturnAnswer(StrEnum):
    SEARCH = "search"
    SEND = "send"
    UNSURE = "unsure"


class StaleAnswer(StrEnum):
    FRESH = "fresh"
    STALE = "stale"
    UNSURE = "unsure"


ANSWERS: dict[str, type[StrEnum]] = {
    TEMPLATE_RISK: DecisionAnswer,
    TEMPLATE_ADDRESSED: AddressedAnswer,
    TEMPLATE_STEP_DONE: StepAnswer,
    TEMPLATE_PLAN_STALE: StaleAnswer,
    TEMPLATE_GRANT: GrantAnswer,
    TEMPLATE_RETURN: ReturnAnswer,
}
DEFAULTS: dict[str, StrEnum] = {
    TEMPLATE_RISK: DecisionAnswer.ASK,
    TEMPLATE_ADDRESSED: AddressedAnswer.UNSURE,
    TEMPLATE_STEP_DONE: StepAnswer.UNSURE,
    TEMPLATE_PLAN_STALE: StaleAnswer.STALE,
    TEMPLATE_GRANT: GrantAnswer.YES,  # fail closed: no answer asks
    TEMPLATE_RETURN: ReturnAnswer.SEND,  # fail closed: no answer asks
}
# The model's own "not sure" for each template: it always means the template's default.
UNSURE: dict[str, StrEnum] = {
    TEMPLATE_RISK: DecisionAnswer.ASK,
    TEMPLATE_ADDRESSED: AddressedAnswer.UNSURE,
    TEMPLATE_STEP_DONE: StepAnswer.UNSURE,
    TEMPLATE_PLAN_STALE: StaleAnswer.UNSURE,
    TEMPLATE_GRANT: GrantAnswer.UNSURE,
    TEMPLATE_RETURN: ReturnAnswer.UNSURE,
}
SPAN_NAMES = {
    TEMPLATE_RISK: "decision",
    TEMPLATE_ADDRESSED: "decision_addressed",
    TEMPLATE_STEP_DONE: "decision_step_done",
    TEMPLATE_PLAN_STALE: "decision_plan_stale",
    TEMPLATE_GRANT: "decision_grant",
    TEMPLATE_RETURN: "decision_return",
}


class MalformedAnswer(ValueError):
    """The answer was not exactly one of the template's answers. The message never holds the answer text."""


def answers_for(template: object) -> type[StrEnum]:
    kind = ANSWERS.get(template) if type(template) is str else None
    if kind is None:
        raise ValueError("not a decision template id")
    return kind


def parse_for(template: str, text: object) -> StrEnum:
    """Strict: a plain str of at most MAX_OUTPUT_CHARS whose whole trimmed text is exactly one answer."""
    kind = answers_for(template)
    if type(text) is not str or len(text) > MAX_OUTPUT_CHARS:
        raise MalformedAnswer("answer is not a short plain string")
    value = text.strip()
    for answer in kind:
        if answer.value == value:
            return answer
    raise MalformedAnswer("answer is not exactly one of the template's answers")


def accept(template: str, raw: object) -> StrEnum:
    """An exact member of the template's own answer enum, or a plain str that parses strictly."""
    kind = answers_for(template)
    if type(raw) is kind:
        return raw  # exactly this template's enum
    return parse_for(template, raw)
