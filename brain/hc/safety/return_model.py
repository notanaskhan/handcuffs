"""Return in a field the structure can't place: the decisions model decides (return-smart, human 2026-12-23,
ADR 0072). Structure first, then the model; no word list ever qualifies a search.

hc.safety.search_return places a plain Return by AX structure: a search field, a pinned address bar, a field
under a search landmark, an autocompleting web combo box or a native toolbar field just runs; a multi-line
editor and everything else is a send (one tap). What is left (`ambiguous_return`: a single-line text field or
combo box with no search structure, or a text area that autocompletes) used to ask as a send. Now, while Sends
tap (`rules.send_taps`) and the field shows no money (`money_return`, the M3 floor, which keeps the card):
- AlwaysConfirmStage leaves the send card to this stage (`model_decides`).
- A send word in any language or a send icon in the field's label, the text near it or the window title
  (hc.safety.send_words) asks at once (`return:send_word`), with no model call: a fast "asks" signal only,
  never a search qualifier.
- Otherwise the decisions model gets one fixed question (return.v1, hc.decide.return_question): `search` just
  runs (`note:return.model_search`); `send`, `unsure`, a timeout, a malformed answer, an error, no decisions
  model routed, or an app outside `ctx.allowed_apps` / Private mode's one app (its data never leaves the Mac)
  ask once: `always_confirm.send` with `return:model_send` or `return:model_none`.
ADR 0081: when the user's own words asked for a send (hc.safety.asked_gate.send_runs), such a Return just runs
with `note:always_confirm.send_asked`, without the model call. A stop cancels the await (CancelledError
propagates); the gate's view-change check applies as for any stage.
"""

import asyncio
from collections.abc import Awaitable
from typing import Any

from hc.core.action import Action, Verb
from hc.core.match import FIELD_CAP, normalise
from hc.decide.checks import DecisionChecks, ReturnQuestion
from hc.decide.from_action import return_question
from hc.safety.asked_gate import NOTE_RULE as ASKED_NOTE
from hc.safety.asked_gate import send_runs
from hc.safety.confirm_rules import SEND_RULE
from hc.safety.gate import NOTE, GateContext, Outcome, StageResult
from hc.safety.intent import LINE_BREAKS, TargetInfo, lookup, normalise_combo
from hc.safety.label_words import money
from hc.safety.search_return import (
    AMBIGUOUS_RETURN,
    STRUCT_KINDS,
    ambiguous_return,
    field_facts,
    plain_return,
    search_kind,
)
from hc.safety.send_words import send_word

SEND_WORD, MODEL_SEND, MODEL_NONE = "return:send_word", "return:model_send", "return:model_none"
SEARCH_NOTE = f"{NOTE}return.model_search"
_ALLOW = StageResult(Outcome.ALLOW)
_PROPAGATE = (asyncio.CancelledError, KeyboardInterrupt, SystemExit)


def money_return(action: Action, ctx: GateContext) -> bool:
    """M3: a Return (or a typed line break, judged like one) whose field shows money (a price, a currency, a
    commit-to-pay word). An unknown field counts as money: the send flip must never lower it."""
    if action.verb is Verb.PUT:
        if not any(c in LINE_BREAKS for c in str(action.args.get("text", ""))):
            return False
        ref = action.target
        focus, ok = lookup(ctx.resolver, "resolve", ref) if isinstance(ref, str) and ref else (None, False)
    else:
        combo = action.args.get("combo")
        pressed = normalise_combo(combo) if isinstance(combo, str) and len(combo) <= 200 else None
        if action.verb is not Verb.KEYS or pressed is None or "return" not in pressed:
            return False
        focus, ok = lookup(ctx.resolver, "focused")
    if not ok or focus is None:
        return True
    read = [f[:FIELD_CAP] for f in (focus.label, focus.value, focus.near) if f]
    return money(read, normalise(" ".join(read)))


def structural_floor(action: Action, ctx: GateContext) -> str | None:
    """Security pass HIGH (ADR 0072): a structural search Return (landmark, combo, toolbar) still asks when
    its field shows money ("money"), or a send word or money shows in its label, near text or the window title
    ("send"): a checkout form's autocompleting address box submits the order on Return. Else None."""
    try:
        combo = action.args.get("combo")
        if action.verb is not Verb.KEYS or not plain_return(combo):
            return None
        focus, ok = lookup(ctx.resolver, "focused")
        if search_kind(combo, focus, ok, action.app.bundle_id) not in STRUCT_KINDS or focus is None:
            return None
        if money_return(action, ctx):
            return "money"
        title = _title(ctx.resolver)[:FIELD_CAP]
        label, near = (focus.label or "")[:FIELD_CAP], (focus.near or "")[:FIELD_CAP]
        if send_word([label, near]) or send_word([title]) or money([title], normalise(title)):
            return "send"
        return None
    except Exception:
        return "send"


def _focus(action: Action, ctx: GateContext) -> TargetInfo | None:
    """The focus when this action is a plain Return the structure leaves to the model; else None."""
    combo = action.args.get("combo")
    if action.verb is not Verb.KEYS or not plain_return(combo):
        return None
    focus, ok = lookup(ctx.resolver, "focused")
    return focus if ambiguous_return(combo, focus, ok, action.app.bundle_id) else None


def model_decides(action: Action, ctx: GateContext, reasons: tuple[str, ...], send_taps: bool) -> bool:
    """AlwaysConfirmStage's question: is the classifier's send card for this Return this stage's to give?"""
    try:
        return (send_taps is True and AMBIGUOUS_RETURN in reasons and _focus(action, ctx) is not None
                and not money_return(action, ctx))  # fmt: skip
    except Exception:
        return False


def _card(why: str) -> StageResult:
    return StageResult(Outcome.CONFIRM_MUST, (SEND_RULE,), ("keys:send:return", AMBIGUOUS_RETURN, why))


def _in_scope(action: Action, ctx: GateContext) -> bool:
    bundle = action.app.bundle_id
    if ctx.private_app is not None and bundle != ctx.private_app:
        return False
    return any(app.bundle_id == bundle for app in ctx.allowed_apps)


def _title(resolver: Any) -> str:
    try:
        title = resolver.window_title()
    except Exception:
        return ""
    return title if isinstance(title, str) else ""


class ReturnModelStage:
    name = "return_model"
    skip_after_deny = True  # a denied Return never costs a model call

    def __init__(self, *, send_taps: bool = True) -> None:
        if type(send_taps) is not bool:
            raise TypeError("send_taps must be a bool")
        self.send_taps = send_taps

    def __call__(self, action: Action, ctx: GateContext) -> StageResult | Awaitable[StageResult]:
        try:
            focus = _focus(action, ctx)
            if focus is None or not self.send_taps or money_return(action, ctx):
                return _ALLOW  # not this stage's Return; AlwaysConfirmStage keeps its card
            if send_runs(action, ctx):  # ADR 0081: the user asked for a send; no card, no model call
                return StageResult(Outcome.ALLOW, (), (f"{NOTE}{ASKED_NOTE}",))
            title = _title(ctx.resolver)
            label, near = (focus.label or "")[:FIELD_CAP], (focus.near or "")[:FIELD_CAP]
            if send_word([label, near]) or send_word([title[:FIELD_CAP]]):
                return _card(SEND_WORD)
            checks = ctx.checks
            if checks is None or not _in_scope(action, ctx):
                return _card(MODEL_NONE)
            kind, in_web, autocomplete = field_facts(focus)
            question = return_question(action, kind=kind, in_web=in_web, autocomplete=autocomplete,
                                       label=label, near=near, title=title)  # fmt: skip
        except Exception:
            return _card(MODEL_NONE)
        return self._ask(checks, question)

    async def _ask(self, checks: DecisionChecks, question: ReturnQuestion) -> StageResult:
        try:
            result = await checks.returns(question)
        except _PROPAGATE:
            raise
        except Exception:
            return _card(MODEL_NONE)
        if result.bound_to != question.bound_to:
            return _card(MODEL_NONE)
        if result.source == "model" and result.answer == "search":
            return StageResult(Outcome.ALLOW, (), (SEARCH_NOTE,))
        if result.source == "model" and result.answer == "send":
            return _card(MODEL_SEND)
        return _card(MODEL_NONE)  # unsure, no answer in time, malformed, offline: the default asks
