"""The session's DecisionChecks (F092, ADR 0018): the routed decisions model behind the decide interface.

`build_checks` makes one DecisionChecks per session. With a `DecisionRoute` (routing.toml's [decisions] job,
or a test's FakeProvider) its decider is a ModelDecider whose request factory builds the template's prompt
(prompts/decision.py for risk.v1, prompts/decision_checks.py for the others) with the session's fence
tag; with none, the checks are heuristics only. The gate's per-stage limit is passed in so a timeout that
wouldn't end well inside it is refused at start. A request's turn is the question's, or a fresh TurnId when
it has none (spans only). A decision request never holds an image, the task, the planner prompt or the
element table. F151: `on_call` (the session's DecisionCalls.open) records each decisions-model call for
the running cost estimate.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from hc.core.clock import Clock
from hc.core.ids import TurnId
from hc.core.spans import SpanRecorder
from hc.decide.addressed import AddressedQuestion
from hc.decide.calls import CallSink
from hc.decide.checks import DecisionChecks
from hc.decide.from_action import StaleQuestion, StepQuestion
from hc.decide.grant_question import GrantQuestion
from hc.decide.model import ModelDecider
from hc.decide.question import DecisionQuestion
from hc.decide.return_question import ReturnQuestion
from hc.prompts.decision import DECISION_MAX_OUTPUT_TOKENS, DecisionPrompt, build_decision_prompt
from hc.prompts.decision_checks import (
    build_addressed_prompt,
    build_grant_prompt,
    build_plan_stale_prompt,
    build_return_prompt,
    build_step_done_prompt,
)
from hc.providers.base import ProviderRequest
from hc.safety.gate import STAGE_TIMEOUT_S


@dataclass(frozen=True, slots=True)
class DecisionRoute:
    provider: Any  # a hc.providers Provider (Any: the CLI holds it and may not import providers)
    model: str
    custom_host: bool = False  # F151: a custom host is never priced

    def __repr__(self) -> str:
        return f"DecisionRoute(model={self.model!r})"


class _NoSpans:
    def span(self, **_: object) -> None:
        return None


def prompt_for(question: object, tag: str) -> DecisionPrompt:
    """The template's prompt for one question, by its exact type."""
    if type(question) is DecisionQuestion:
        return build_decision_prompt(template=question.template, app=question.app, verb=question.verb,
                                     intent=question.intent, summary=question.summary, target=question.target,
                                     tag=tag)  # fmt: skip
    if type(question) is AddressedQuestion:
        return build_addressed_prompt(agent_name=question.agent_name, other_names=question.other_names,
                                      utterance=question.utterance, tag=tag)  # fmt: skip
    if type(question) is StepQuestion:
        f = question.facts
        return build_step_done_prompt(app=f.app, verb=f.verb, intent=f.intent, verify=question.verify.value,
                                      target=f.target, summary=f.summary, before=question.before,
                                      after=question.after, tag=tag)  # fmt: skip
    if type(question) is StaleQuestion:
        rows = [(r.facts.verb, r.facts.summary, r.facts.target, r.now) for r in question.remaining]
        return build_plan_stale_prompt(app=question.app, change=question.change, remaining=rows, tag=tag)
    if type(question) is GrantQuestion:
        return build_grant_prompt(app=question.app, verb=question.verb, label=question.label,
                                  near=question.near, tag=tag)  # fmt: skip
    if type(question) is ReturnQuestion:
        return build_return_prompt(app=question.app, kind=question.kind, in_web=question.web_page,
                                   autocomplete=question.autocompletes, label=question.label,
                                   near=question.near, title=question.title, tag=tag)  # fmt: skip
    raise TypeError("not a decision question")


def request_factory(tag: str, model: str) -> Callable[[Any], ProviderRequest]:
    def make(question: Any) -> ProviderRequest:
        prompt = prompt_for(question, tag)
        return ProviderRequest(agent=question.agent, turn=question.turn or TurnId.new(), app=question.app,
                               model=model, system=prompt.system, prompt=prompt.user,
                               max_output_tokens=DECISION_MAX_OUTPUT_TOKENS)  # fmt: skip

    return make


def build_checks(route: DecisionRoute | None, *, tag: str, clock: Clock, timing: SpanRecorder | None,
                 on_call: CallSink | None = None) -> DecisionChecks:  # fmt: skip
    spans: SpanRecorder = timing if timing is not None else _NoSpans()
    if route is not None and type(route) is not DecisionRoute:
        raise TypeError("decisions must be a DecisionRoute or None")
    decider = None
    if route is not None:
        decider = ModelDecider(route.provider, request_factory(tag, route.model), clock=clock, timing=spans,
                               on_call=on_call)  # fmt: skip
    return DecisionChecks(decider=decider, clock=clock, timing=spans, gate_limit_s=STAGE_TIMEOUT_S)
