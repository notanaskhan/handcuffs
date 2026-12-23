"""The one helper that turns an Action into decision-question data (F092 note from F030/F046; ADR 0018).

`action_facts` is the only code under hc/decide that reads an Action's args. It keeps the ids (action, agent,
turn), the app, the verb and the intent the CALLER classified (safety.intent.classify; never Action.intent),
the target text the caller got from the resolver (`TargetText`: the label, plus `near` only for a control
whose label doesn't name it; never the element's value) and a summary built from args:
put -> the text (TYPED_MAX), or SECURE for a secure target; keys -> the combo; pick -> the item; launch ->
the app asked for; scroll -> the direction; anything else -> the verb alone.
`risk_question`, `step_question` and `stale_question` build the three action-based questions from it;
`grant_question` (music-fixes) builds grant.v1's from the action's ids and the control's label and near text.
Everything textual here is untrusted and capped; `prompts/decision*.py` fences it.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from hc.core.action import Action, IntentClass, Verb
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AppRef, require
from hc.decide.answers import TEMPLATE_PLAN_STALE, TEMPLATE_STEP_DONE
from hc.decide.grant_question import GrantQuestion
from hc.decide.question import DecisionQuestion
from hc.decide.return_question import ReturnQuestion

SECURE = "[secure field]"
TYPED_MAX = 120
COMBO_MAX = 40
ITEM_MAX = 80
LABEL_MAX = 120
READBACK_MAX = 120
REMAINING_MAX = 3


@dataclass(frozen=True, slots=True)
class TargetText:
    """The resolver's text for the target, never its value; `near` only when the label doesn't name it."""

    label: str = ""
    near: str = ""
    secure: bool = False

    def __post_init__(self) -> None:
        require(self.label, str, "TargetText.label")
        require(self.near, str, "TargetText.near")
        if type(self.secure) is not bool:
            raise TypeError("TargetText.secure must be a bool")

    @property
    def text(self) -> str:
        joined = " ".join(p for p in (self.label, self.near) if p)
        return joined[:LABEL_MAX]


@dataclass(frozen=True, slots=True, kw_only=True)
class ActionFacts:
    action_id: ActionId
    agent: AgentId
    turn: TurnId | None
    app: AppRef
    verb: Verb
    intent: IntentClass | None
    target: str
    summary: str
    secure: bool


def _arg(action: Action, key: str, limit: int) -> str:
    value = action.args.get(key, "")
    return str(value)[:limit] if isinstance(value, (str, int)) and not isinstance(value, bool) else ""


def _summary(action: Action, secure: bool) -> str:
    verb = action.verb
    if verb is Verb.PUT:
        return f"put {SECURE}" if secure else f"put {_arg(action, 'text', TYPED_MAX)}"
    if verb is Verb.KEYS:
        return f"keys {_arg(action, 'combo', COMBO_MAX)}"
    if verb is Verb.PICK:
        return f"pick {_arg(action, 'item', ITEM_MAX)}"
    if verb is Verb.LAUNCH:
        return f"launch {_arg(action, 'app', ITEM_MAX)}"
    if verb is Verb.SCROLL:
        return f"scroll {_arg(action, 'direction', 16)}"
    return verb.value


def action_facts(action: Action, *, intent: IntentClass | None, target: TargetText) -> ActionFacts:
    if type(action) is not Action:
        raise TypeError("action_facts needs an Action")
    if intent is not None and type(intent) is not IntentClass:
        raise TypeError("intent must be an IntentClass or None (the classifier's, never Action.intent)")
    if type(target) is not TargetText:
        raise TypeError("target must be a TargetText")
    return ActionFacts(action_id=action.id, agent=action.agent.id, turn=action.turn, app=action.app,
                       verb=action.verb, intent=intent, target=target.text, secure=target.secure,
                       summary=_summary(action, target.secure))  # fmt: skip


def risk_question(action: Action, *, intent: IntentClass | None, target: TargetText) -> DecisionQuestion:
    f = action_facts(action, intent=intent, target=target)
    return DecisionQuestion(action_id=f.action_id, agent=f.agent, turn=f.turn, app=f.app, verb=f.verb,
                            intent=f.intent, summary=f.summary, target=f.target)  # fmt: skip


def grant_question(action: Action, *, label: str, near: str) -> GrantQuestion:
    """music-fixes (grant.v1): the action's own ids, app and verb, and the control's label and the dialog text
    near it (both untrusted, capped by GrantQuestion). Never the value or any typed text."""
    if type(action) is not Action:
        raise TypeError("grant_question needs an Action")
    return GrantQuestion(action_id=action.id, agent=action.agent.id, turn=action.turn, app=action.app,
                         verb=action.verb, label=label, near=near)  # fmt: skip


def return_question(action: Action, *, kind: str, in_web: bool, autocomplete: bool | None, label: str,
                    near: str, title: str) -> ReturnQuestion:  # fmt: skip
    """return-smart (return.v1, ADR 0071): the action's own ids and app, our facts about the field, and its
    label, near text and window title (untrusted, capped by ReturnQuestion). Never the value or typed text."""
    if type(action) is not Action:
        raise TypeError("return_question needs an Action")
    return ReturnQuestion(action_id=action.id, agent=action.agent.id, turn=action.turn, app=action.app,
                          kind=kind, web_page=in_web, autocompletes=autocomplete, label=label, near=near,
                          title=title)  # fmt: skip


class Verify(StrEnum):
    """The verify outcome of a step (F061's vocabulary), a trusted head line in the step question."""

    VERIFIED = "verified"
    FAILED = "failed"
    REFUSED = "refused"
    UNVERIFIABLE = "unverifiable"


@dataclass(frozen=True, slots=True)
class Readback:
    """The target's state read back around an act. `value` is screen text: capped; hidden when secure."""

    value: str | None = None
    selected: bool | None = None
    children: int | None = None
    title: str | None = None

    def __post_init__(self) -> None:
        for name in ("value", "title"):
            text = getattr(self, name)
            if text is not None:
                require(text, str, f"Readback.{name}")
                object.__setattr__(self, name, text[:READBACK_MAX])
        if self.selected is not None and type(self.selected) is not bool:
            raise TypeError("Readback.selected must be a bool or None")
        if self.children is not None and (type(self.children) is not int or self.children < 0):
            raise TypeError("Readback.children must be a non-negative int or None")


def _hidden(readback: Readback) -> Readback:
    return Readback(value=None if readback.value is None else SECURE, selected=readback.selected,
                    children=readback.children, title=readback.title)  # fmt: skip


@dataclass(frozen=True, slots=True, kw_only=True)
class StepQuestion:
    facts: ActionFacts
    verify: Verify
    before: Readback
    after: Readback
    expected: str | None  # the typed text of a non-secure put (the heuristic compares the readback with it)
    template: str = field(default=TEMPLATE_STEP_DONE, init=False)

    @property
    def action_id(self) -> ActionId:
        return self.facts.action_id

    @property
    def agent(self) -> AgentId:
        return self.facts.agent

    @property
    def turn(self) -> TurnId | None:
        return self.facts.turn

    @property
    def app(self) -> AppRef:
        return self.facts.app

    @property
    def bound_to(self) -> str:
        return str(self.facts.action_id)


def step_question(
    action: Action, *, intent: IntentClass | None, target: TargetText, verify: Verify, before: Readback,
    after: Readback,
) -> StepQuestion:  # fmt: skip
    if type(verify) is not Verify or type(before) is not Readback or type(after) is not Readback:
        raise TypeError("step_question needs a Verify and two Readbacks")
    f = action_facts(action, intent=intent, target=target)
    if f.secure:
        before, after = _hidden(before), _hidden(after)
    expected = _arg(action, "text", TYPED_MAX) if f.verb is Verb.PUT and not f.secure else None
    return StepQuestion(facts=f, verify=verify, before=before, after=after, expected=expected)


@dataclass(frozen=True, slots=True)
class ScreenChange:
    """Our own counts and flags about how the screen changed since the plan was made (trusted head lines)."""

    rows_added: int = 0
    rows_removed: int = 0
    rows_changed: int = 0
    title_changed: bool = False
    same_gen: bool = False
    refs_missing: int = 0
    refs_moved: int = 0

    def __post_init__(self) -> None:
        for name in ("rows_added", "rows_removed", "rows_changed", "refs_missing", "refs_moved"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise TypeError(f"ScreenChange.{name} must be a non-negative int")
        if type(self.title_changed) is not bool or type(self.same_gen) is not bool:
            raise TypeError("ScreenChange flags must be bools")


@dataclass(frozen=True, slots=True)
class Remaining:
    facts: ActionFacts  # facts.target is the label when the plan was made
    now: str  # the same ref's label now ("" when it is gone)


@dataclass(frozen=True, slots=True, kw_only=True)
class StaleQuestion:
    remaining: tuple[Remaining, ...]  # the next REMAINING_MAX planned actions, the next one first
    change: ScreenChange
    template: str = field(default=TEMPLATE_PLAN_STALE, init=False)

    @property
    def action_id(self) -> ActionId:
        return self.remaining[0].facts.action_id

    @property
    def agent(self) -> AgentId:
        return self.remaining[0].facts.agent

    @property
    def turn(self) -> TurnId | None:
        return self.remaining[0].facts.turn

    @property
    def app(self) -> AppRef:
        return self.remaining[0].facts.app

    @property
    def bound_to(self) -> str:
        return str(self.action_id)


def stale_question(
    remaining: Sequence[tuple[Action, IntentClass | None, TargetText, TargetText]], *, change: ScreenChange
) -> StaleQuestion:
    """`remaining`: (action, intent, target when planned, target now) per queued action, the next first."""
    if type(change) is not ScreenChange:
        raise TypeError("stale_question needs a ScreenChange")
    rows = tuple(
        Remaining(action_facts(a, intent=i, target=before), now.text)
        for a, i, before, now in list(remaining)[:REMAINING_MAX]
    )
    if not rows:
        raise ValueError("stale_question needs at least one remaining action")
    return StaleQuestion(remaining=rows, change=change)
