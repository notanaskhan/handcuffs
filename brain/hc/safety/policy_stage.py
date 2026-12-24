"""Policy stage (docs/policy.md, ADR 0074): decides the table rows no older stage owns, straight from
rules/policy.toml: password managers, permission prompts, CAPTCHAs, the payment step and unsaved work; and
every `files` step (file-tools, ADR 0079: a trash of more than 10 items, an overwrite and runnable opens
ask, the rest just run; ADR 0081); every integration step (ADR 0085: moving or deleting an event with other
attendees is a send, it asks unless the session's send setting is "never_ask"; the rest just run).

It names the action's kinds (hc.safety.policy.kinds_of; a tap is a click, plus close or quit when the
classifier calls it one), adds the computer-use member's kind from the resolver's hit-test extras when there
is one (it can only raise: `decide` takes the strictest kind), reads the facts (hc.safety.policy_facts) and
returns the table's outcome with the row's rule id. It sits right after fence text. It never lowers anything
(the gate's merge is most-restrictive), and anything it can't read adds nothing: the older stages and the
fail-closed secure-field rule own unreadable elements. A raise is the gate's internal-error deny.
"""

import json

from hc.core.action import Action, Verb
from hc.safety import policy_facts as facts
from hc.safety.confirm_rules import SEND_RULE
from hc.safety.gate import GateContext, Outcome, StageResult
from hc.safety.policy import CU_KINDS, DELETES_FREE, TRASH_FEW_MAX, Kind, Situation, decide, kinds_of

S = Situation
_TOUCHES_NOTHING = frozenset({Verb.SAY, Verb.ASK, Verb.DONE, Verb.FAIL, Verb.WAIT})  # hard_deny.EXEMPT
_ALLOW = StageResult(Outcome.ALLOW)
SEND_ID = SEND_RULE


def _password_manager(action: Action, ctx: GateContext) -> bool:
    from hc.safety.hard_deny import launch_target  # hard_deny imports the gate's peers
    from hc.safety.risk import default_rules

    vaults = default_rules().password_managers

    def under(bundle: str) -> bool:
        b = bundle.casefold()
        return any(b == v or b.startswith(v + ".") for v in vaults)

    if action.verb is Verb.LAUNCH:  # a launch leaves the task's app untouched: only the launched app counts
        launched, _ = launch_target(action, ctx)
        return launched is not None and under(launched)
    return under(action.app.bundle_id)


def situations(action: Action, ctx: GateContext, kinds: tuple[Kind, ...]) -> set[Situation]:
    """The policy-stage rows this action is in (never the older stages' rows)."""
    found: set[Situation] = set()
    if _password_manager(action, ctx):
        found.add(S.PASSWORD_MANAGER)
    extra = facts.extras(ctx.resolver)
    target = facts.element(action, ctx.resolver)
    if facts.permission(facts.grant_reasons(action, ctx.resolver)):
        found.add(S.PERMISSION_PROMPT)
    if extra.captcha or facts.captcha(target):
        found.add(S.CAPTCHA)
    if extra.payment or facts.payment(target) or facts.card_number_text(action):
        found.add(S.PAYMENT_STEP)
    if facts.discard(target) or (extra.unsaved and not {Kind.QUIT, Kind.CLOSE}.isdisjoint(kinds)):
        found.add(S.UNSAVED_WORK)
    return found


def few_to_trash(action: Action) -> bool:
    """ADR 0081: a `trash` whose stat facts name every item, at most TRASH_FEW_MAX in all (each folder's
    nested contents counted). Anything unknown, malformed or uncounted is False (the delete row asks)."""
    args = action.args
    count, text = args.get("count"), args.get("items")
    if args.get("op") != "trash" or type(count) is not int or not 0 < count <= TRASH_FEW_MAX:
        return False
    try:
        items = json.loads(text) if isinstance(text, str) else None
    except ValueError:
        return False
    if not isinstance(items, list) or len(items) != count or not all(isinstance(i, dict) for i in items):
        return False
    total = 0
    for item in items:
        inside = item.get("inside")
        if item.get("kind") == "folder" and (type(inside) is not int or inside < 0):
            return False  # a folder whose contents weren't counted
        total += 1 + (inside if type(inside) is int and inside > 0 else 0)
    return total <= TRASH_FEW_MAX


def file_situations(action: Action, kinds: tuple[Kind, ...]) -> set[Situation]:
    """ADR 0079: a `files` step's rows, from its own args (the decision's digest binds them and the client
    re-checks them at post time): a trash of at most 10 items is the trash_few row (just runs, ADR 0081), any
    other trash the delete row; an overwrite (the stat step
    found the destination) is the overwrite row; an open of something runnable is the grant row. Unknown or
    wrong-typed facts read as the strict answer."""
    found: set[Situation] = set()
    if Kind.FILE_TRASH in kinds:
        found.add(S.TRASH_FEW if few_to_trash(action) else S.DELETE_CONTROL)
    if Kind.FILE_CHANGE in kinds and action.args.get("overwrite") != 0:
        found.add(S.FILE_OVERWRITE)
    if Kind.FILE_OPEN in kinds and action.args.get("runnable") != 0:
        found.add(S.GRANT_CONTROL)
    return found


def integration_situations(action: Action, kinds: tuple[Kind, ...]) -> set[Situation]:
    """ADR 0085: moving or deleting an event that has other attendees notifies them: the send row. The fact is
    the client's read-only stat (`attendees`, bound into the ticket's `judged` and re-checked before the
    change); anything but a plain 0 reads as attendees (fail closed). A create carries no invitees (the tool
    refuses them), so it is the ordinary row. Security pass 2026-12-25: a delete after DELETES_FREE others in
    the same task is the delete row (asks)."""
    args = action.args
    found: set[Situation] = set()
    if Kind.CALENDAR_CHANGE in kinds and args.get("op") != "create" and args.get("attendees") != 0:
        found.add(S.SEND_CONTROL)
    deletes = args.get("deletes")
    if args.get("op") == "delete" and (type(deletes) is not int or deletes >= DELETES_FREE):
        found.add(S.DELETE_CONTROL)  # security pass: more than DELETES_FREE deletes in one task ask
    return found


def kinds_for(action: Action, ctx: GateContext) -> tuple[Kind, ...]:
    """The base kind, plus the computer-use member's kind when the hit-test extras name a known member."""
    base = kinds_of(action, ctx.resolver)
    member = facts.extras(ctx.resolver).member
    refined = CU_KINDS.get(member) if member is not None else None
    return base if refined is None or refined in base else (*base, refined)


class PolicyStage:
    name = "policy"

    def __init__(self, *, send_taps: bool = True) -> None:
        if type(send_taps) is not bool:
            raise TypeError("send_taps must be a bool")
        self.send_taps = send_taps  # False: routing.toml [planner] sends = "never_ask" (ADR 0084)

    def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        if action.verb in _TOUCHES_NOTHING:
            return _ALLOW
        kinds = kinds_for(action, ctx)
        found = situations(action, ctx, kinds)
        if action.verb is Verb.FILE:  # ADR 0079: the table decides every file step, the ordinary row included
            found |= file_situations(action, kinds)
        elif action.verb is Verb.INTEGRATION:  # ADR 0085: the table decides every integration step too
            found |= integration_situations(action, kinds)
        elif not found:
            return _ALLOW
        verdict = decide(kinds, found)
        if verdict.outcome is Outcome.ALLOW:
            return _ALLOW
        if verdict.outcome is Outcome.CONFIRM_MUST and not self.send_taps and verdict.rule_ids == (SEND_ID,):
            # ADR 0084 "never ask" for sends: an event change that notifies attendees runs, with the note
            return StageResult(Outcome.ALLOW, (), (f"note:{SEND_ID}",))
        return StageResult(verdict.outcome, verdict.rule_ids, verdict.reasons)


__all__ = [
    "PolicyStage",
    "few_to_trash",
    "file_situations",
    "integration_situations",
    "kinds_for",
    "situations",
]
