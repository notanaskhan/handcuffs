"""Safety gate: every action on every path goes through decide() (spec S-1, S-2, plan.md 6).

Stages run in order and the most restrictive outcome wins. The gate fails closed: a stage that raises or
returns anything but a well-formed StageResult, or an empty stage list, denies. Bad input raises
GateInputError, which callers treat as deny. In Rehearsal (the default) nothing may run or ask: every
non-deny outcome becomes `rehearse`, and `would` says what Live would have done. Stages that can fail softly
(risk, F045) catch their own errors; the deny fallback is only for stages that raise. Reasons and rule ids
are ids only (enforced by pattern), never screen text or exception messages.

Stages are trusted code but are still handled defensively: mode and action ids are read before any stage
runs, results must be exact StageResult/tuple types and are copied before use, async stages are awaited
under STAGE_TIMEOUT_S, and a sync stage must never block (it would hold the event loop and delay stop
handling). The one async stage is `risk_model` (F092, ADR 0018): it awaits the decisions model through
`GateContext.checks` (the decide interface; safety never imports providers). A stage whose
`skip_after_deny` reads exactly True is not run once an earlier stage already denied: DENY is the strictest
outcome, so skipping can't change any outcome, it only saves the model call (ADR 0007's skip rule). A
missing, raising or non-bool flag runs the stage. The shown view (the resolver's table gen, the action's
target and the focused element) is read right before and right after each await of a stage (never around a
sync stage, so a stateful resolver sees no extra reads); if it changed under the await, the action is denied
(`gate.view_changed`): no stage's verdict may be about a view other than the one the action will run on.
Stages share the context, so a stage could change what later stages see; stages are our own reviewed code.
Input is only ever sent with a gate ticket (hc.safety.tickets, F037): a Live decision that may lead to
input is recorded in hc.safety.ledger, and only recorded decisions can be ticketed.
"""

import asyncio
import inspect
import math
import re
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from hc.core.action import Action
from hc.core.catalog import AppCatalog
from hc.core.claims import ClaimRegistry
from hc.core.clock import Clock, SystemClock
from hc.core.ids import ActionId
from hc.core.refs import AgentRef, AppRef
from hc.decide.checks import DecisionChecks
from hc.decide.verdict import Verdict
from hc.safety import ledger
from hc.safety.asked import NOTHING, AskedFacts
from hc.safety.labels import Labels


class Outcome(StrEnum):
    ALLOW = "allow"
    CONFIRM_HEADS_UP = "confirm_heads_up"
    CONFIRM_MUST = "confirm_must"
    DENY = "deny"
    REHEARSE = "rehearse"


STRICTNESS = {Outcome.ALLOW: 0, Outcome.CONFIRM_HEADS_UP: 1, Outcome.CONFIRM_MUST: 2, Outcome.DENY: 3}
FENCE_TAG = re.compile(r"[0-9a-f]{8,32}")  # the same shape as hc.observe.fence.new_tag()
RULE_ID = re.compile(r"[a-z_]+\.[a-z0-9_]+")
REASON = re.compile(r"[a-z0-9_:.+\-]{1,96}")
INTERNAL_ERROR = "gate.internal_error"
VIEW_CHANGED = "gate.view_changed"  # the shown view changed while a stage was awaited (F092 security LOW 1)
VIEW_CHANGED_RESULT_REASON = "gate:view_changed"
NOTE = "note:"  # F187: an allow result's reason with this prefix names the rule that let it just run
STAGE_TIMEOUT_S = 1.0
_PROPAGATE = (KeyboardInterrupt, SystemExit, asyncio.CancelledError)
_NAME = re.compile(r"[^a-z0-9_]")


class Mode(StrEnum):
    REHEARSAL = "rehearsal"
    LIVE = "live"


class GateInputError(ValueError):
    """decide() was called with something that isn't an Action and a GateContext. Treat as deny."""


@dataclass(frozen=True, slots=True)
class GateContext:
    """What the stages may look at. Grows with profile/allowed apps, claims, private mode and table gen."""

    resolver: Any
    mode: Mode = Mode.REHEARSAL
    ui_language: str | None = None
    allowed_apps: tuple[AppRef, ...] = ()  # empty: no app may be touched (fail closed); F030 --app fills it
    self_bundle_ids: frozenset[str] = frozenset()  # our client's bundle id, the CLI's host terminal/editor
    claims: ClaimRegistry | None = None  # None: scope denies (F041); F030 passes the session's
    labels: Labels | None = None  # None: all off (F040); F030 fills them from the agent's profile
    decision: Verdict | None = None  # F046: awaited before the gate, for this action only; None: heuristics
    fence_tag: str | None = None  # the session's fence tag (F047 Rev 4): typed text holding it is denied
    private_app: str | None = None  # F042: Private mode's one app (exact bundle id); None: off
    checks: DecisionChecks | None = None  # F092: the session's decision checks (risk_model); None: heuristics
    ask_before_bring_forward: bool = False  # F053: the agent's toggle (Q11: off); on -> confirm_must first
    self_pids: frozenset[int] = frozenset()  # F187: every handcuffs process (brain, client, app): deny.self
    catalog: AppCatalog | None = None  # F192: the task's app catalog for `launch`; None: allowed_apps
    # Phase A (ADR 0081): what the user's own words asked for (hc.safety.asked.facts over the task text and
    # its
    # follow-ups, Session.hear); never set from the model or the screen. NOTHING: the send class asks.
    asked: AskedFacts = NOTHING

    def __post_init__(self) -> None:
        if type(self.mode) is not Mode:
            raise TypeError("GateContext.mode must be a Mode (never a string or a bool)")
        if not callable(getattr(self.resolver, "resolve", None)):
            raise TypeError("GateContext.resolver must have resolve()")
        if self.ui_language is not None and not isinstance(self.ui_language, str):
            raise TypeError("GateContext.ui_language must be a str or None")
        if type(self.allowed_apps) is not tuple or not all(type(a) is AppRef for a in self.allowed_apps):
            raise TypeError("GateContext.allowed_apps must be a tuple of AppRef")
        if type(self.self_bundle_ids) is not frozenset:
            raise TypeError("GateContext.self_bundle_ids must be a frozenset of bundle ids")
        if type(self.self_pids) is not frozenset or not all(type(p) is int and p > 0 for p in self.self_pids):
            raise TypeError("GateContext.self_pids must be a frozenset of positive ints")
        if type(self.asked) is not AskedFacts:
            raise TypeError("GateContext.asked must be AskedFacts")
        if self.catalog is not None and type(self.catalog) is not AppCatalog:
            raise TypeError("GateContext.catalog must be an AppCatalog or None")
        if self.claims is not None and type(self.claims) is not ClaimRegistry:
            raise TypeError("GateContext.claims must be a ClaimRegistry or None")
        if self.labels is not None and type(self.labels) is not Labels:
            raise TypeError("GateContext.labels must be Labels or None")
        if self.decision is not None and type(self.decision) is not Verdict:
            raise TypeError("GateContext.decision must be a Verdict or None")
        if type(self.ask_before_bring_forward) is not bool:
            raise TypeError("GateContext.ask_before_bring_forward must be a bool")
        if self.checks is not None and type(self.checks) is not DecisionChecks:
            raise TypeError("GateContext.checks must be DecisionChecks or None")
        if self.fence_tag is not None and (
            type(self.fence_tag) is not str or not FENCE_TAG.fullmatch(self.fence_tag)
        ):
            raise ValueError(
                "GateContext.fence_tag must be the session's fence tag (8-32 lowercase hex) or None"
            )
        for bundle in self.self_bundle_ids:
            AppRef(bundle_id=bundle, pid=None, name="self")  # same bundle-id validation as everywhere else
        if self.private_app is not None:
            if type(self.private_app) is not str:
                raise TypeError("GateContext.private_app must be a bundle id or None")
            AppRef(bundle_id=self.private_app, pid=None, name="private")


@dataclass(frozen=True, slots=True)
class StageResult:
    outcome: Outcome
    rule_ids: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class GateDecision:
    decision_id: str
    action_id: ActionId
    agent: AgentRef
    app: AppRef
    mode: Mode
    outcome: Outcome
    would: Outcome | None
    rule_ids: tuple[str, ...]
    reasons: tuple[str, ...]
    elapsed_ms: float


def new_decision_id() -> str:
    return f"dec_{secrets.token_hex(12)}"


def _copy(result: object) -> StageResult | None:
    """A fresh, validated StageResult, or None. Exact types only, so nothing can change between reads."""
    if type(result) is not StageResult:
        return None
    outcome, rule_ids, reasons = result.outcome, result.rule_ids, result.reasons
    if type(outcome) is not Outcome or outcome not in STRICTNESS:
        return None
    if type(rule_ids) is not tuple or type(reasons) is not tuple:
        return None
    ids, why = tuple(rule_ids), tuple(reasons)
    if not all(type(r) is str and RULE_ID.fullmatch(r) for r in ids):
        return None
    if not all(type(r) is str and REASON.fullmatch(r) for r in why):
        return None
    if outcome is not Outcome.ALLOW and not ids:
        return None
    return StageResult(outcome, ids, why)


def _stage_name(stage: object) -> str:
    try:
        name = getattr(stage, "name", None)
        raw = name if type(name) is str else type(stage).__name__
    except Exception:
        raw = "unnamed"
    return _NAME.sub("_", raw.lower())[:48] or "unnamed"


def _skips_after_deny(stage: object) -> bool:
    """Only an exact bool True skips; a missing, raising or non-bool flag means the stage runs."""
    try:
        flag = getattr(stage, "skip_after_deny", False)
    except Exception:
        return False
    return type(flag) is bool and flag


def _only_after_card(stage: object) -> bool:
    """F187 (ADR 0055 § 5): a stage flagged exactly True runs only once an earlier stage asked for a card."""
    try:
        flag = getattr(stage, "only_after_card", False)
    except Exception:
        return False
    return type(flag) is bool and flag


def _internal(name: str, detail: str = "") -> StageResult:
    return StageResult(Outcome.DENY, (INTERNAL_ERROR,), (f"stage:{name}{detail}",))


_UNREADABLE = object()


def _view(action: Action, ctx: GateContext) -> tuple[object, ...]:
    """What the stages saw of the shown view: table gen, the target and the focused element (or markers)."""
    resolver, out = ctx.resolver, []
    for read in ("table_gen", "resolve", "focused"):
        try:
            if read == "resolve":
                out.append(resolver.resolve(action.target) if isinstance(action.target, str) else None)
            else:
                out.append(getattr(resolver, read)())
        except Exception:
            out.append(_UNREADABLE)
    return tuple(out)


def _same_view(before: tuple[object, ...], after: tuple[object, ...]) -> bool:
    try:
        return all(a is b or (a is not _UNREADABLE and b is not _UNREADABLE and a == b)
                   for a, b in zip(before, after, strict=True))  # fmt: skip
    except Exception:
        return False


async def _run(stage: Any, action: Action, ctx: GateContext, timeout_s: float) -> tuple[StageResult, bool]:
    """The stage's result, and whether the shown view changed while it was awaited."""
    name, changed = _stage_name(stage), False
    try:
        result = stage(action, ctx)
        if inspect.isawaitable(result):
            before = _view(action, ctx)
            try:
                async with asyncio.timeout(timeout_s) as limit:
                    result = await result
            finally:
                changed = not _same_view(before, _view(action, ctx))
            if limit.expired():  # the stage swallowed the timeout's cancellation: still too late
                return _internal(name, ":timeout"), changed
        if inspect.iscoroutine(result):
            result.close()  # a coroutine returning a coroutine: never awaited, and denied below
    except _PROPAGATE:
        raise
    except BaseExceptionGroup as group:  # a stage using a TaskGroup: cancellation still propagates
        if group.subgroup(_PROPAGATE) is not None:
            raise
        return _internal(name), changed
    except TimeoutError:
        return _internal(name, ":timeout"), changed
    except BaseException:  # fail closed; the message may hold anything, so it is never recorded
        return _internal(name), changed
    return _copy(result) or _internal(name, ":bad-result"), changed


def allowed_live(decision: GateDecision) -> bool:
    """Whether a decision may be ticketed without a confirmation (hc.safety.tickets, F037)."""
    return type(decision) is GateDecision and decision.outcome is Outcome.ALLOW and decision.mode is Mode.LIVE


class Gate:
    def __init__(
        self, stages: Sequence[Any], clock: Clock | None = None, stage_timeout_s: float = STAGE_TIMEOUT_S
    ) -> None:
        if type(stage_timeout_s) not in (int, float) or not 0 < stage_timeout_s < math.inf:
            raise ValueError("stage_timeout_s must be a finite number > 0")
        self._stages = tuple(stages)
        self._clock = clock or SystemClock()
        self._timeout_s = float(stage_timeout_s)

    async def decide(self, action: Action, ctx: GateContext) -> GateDecision:
        if not isinstance(action, Action) or not isinstance(ctx, GateContext):
            raise GateInputError("decide() needs an Action and a GateContext")
        # Snapshot before any stage runs: a misbehaving stage can't flip Rehearsal to Live or swap the ids.
        mode, action_id, agent, app = ctx.mode, action.id, action.agent, action.app
        epoch = ledger.epoch()  # the key epoch this decision belongs to, even if a stage awaits a reconnect
        start = self._clock.monotonic_ns()
        results: list[StageResult] = []
        for stage in self._stages:
            if _skips_after_deny(stage) and any(r.outcome is Outcome.DENY for r in results):
                continue  # already deny, the strictest outcome: nothing this stage says can change it
            if _only_after_card(stage) and not any(r.outcome is Outcome.CONFIRM_MUST for r in results):
                continue  # F187: the decision model is consulted only for an action already holding a card
            result, changed = await _run(stage, action, ctx, self._timeout_s)
            results.append(result)
            if changed:
                results.insert(0, StageResult(Outcome.DENY, (VIEW_CHANGED,), (VIEW_CHANGED_RESULT_REASON,)))
                break  # the verdicts so far were about another view
        if not results:
            results = [StageResult(Outcome.DENY, ("gate.no_stages",))]
        outcome = max((r.outcome for r in results), key=STRICTNESS.__getitem__)
        deciding = [r for r in results if r.outcome is outcome and outcome is not Outcome.ALLOW]
        others = [r for r in results if r.outcome is not outcome and r.outcome is not Outcome.ALLOW]
        rule_ids = _unique(rid for r in deciding + others for rid in r.rule_ids)
        reasons = _unique(reason for r in deciding + others for reason in r.reasons)
        # F187: just-runs notes (our own ids) for the "did X" line, audit and redaction, whatever the outcome
        reasons = _unique((*reasons, *(n for r in results for n in r.reasons if n.startswith(NOTE))))
        would = None
        if mode is not Mode.LIVE and outcome is not Outcome.DENY:
            outcome, would = Outcome.REHEARSE, outcome
        elapsed = (self._clock.monotonic_ns() - start) / 1e6
        decision = GateDecision(new_decision_id(), action_id, agent, app, mode, outcome, would, rule_ids,
                                reasons, elapsed)  # fmt: skip
        if mode is Mode.LIVE and outcome is not Outcome.DENY:
            from hc.safety.ticket_body import remember  # ticket_body imports this module

            remember(decision, action, ctx, epoch)  # F037: only decisions recorded here can be ticketed
        return decision


def _unique(items: Any) -> tuple[str, ...]:
    return tuple(dict.fromkeys(items))
