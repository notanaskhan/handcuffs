"""Wire bodies safety derives from an evaluated Action (F037 rev 2 items 2 and 4).

At decide time the gate calls `remember()` for every Live decision that may lead to input. It records a
digest of the exact Action and the act body built from it and the resolver the stages saw: op and args
from the verb, the element's fingerprint and the table generation, the app (bundle id and pid) and, for
launch, the one allowed bundle id hard-deny checked. Callers never supply wire args. Anything that can't be
derived (a verb with no act, an unresolved target, a missing pid, a bad fingerprint) records no act body,
so no act ticket can be minted for it.
"""

import hashlib
import re
from typing import Any

from hc.core.action import Action, Verb
from hc.core.canonical import canonical_bytes
from hc.safety import cu_body, ledger
from hc.safety.gate import GateContext, GateDecision, Mode, Outcome
from hc.safety.hard_deny import launch_target

FINGERPRINT = re.compile(r"fp_[0-9a-f]{16}")
INT64_MAX = 9223372036854775807
TARGETED = frozenset({Verb.TAP, Verb.PUT, Verb.PICK})
TICKETED = frozenset({Outcome.ALLOW, Outcome.CONFIRM_HEADS_UP, Outcome.CONFIRM_MUST})
_PUT_AT = {"end": "insert", "start": "insert", "selection": "insert", "replace": "set"}


def action_digest(action: Action) -> bytes:
    """SHA-256 over the canonical form of everything the gate evaluated. Raises ValueError/TypeError."""
    obj = {"id": str(action.id), "agent": str(action.agent.id), "verb": action.verb.value,
           "app": {"bundle_id": action.app.bundle_id, "pid": action.app.pid},
           "args": {str(k): v for k, v in action.args.items()}, "target": action.target}  # fmt: skip
    return hashlib.sha256(canonical_bytes(obj)).digest()


def _strs(args: dict[str, Any], *keys: str) -> bool:
    return set(args) == set(keys) and all(type(args[k]) is str for k in keys)


def _wire_args(action: Action, ctx: GateContext) -> dict[str, Any] | None:
    a = dict(action.args)
    verb = action.verb
    if verb is Verb.TAP and not a:
        return {"op": "press"}
    if verb is Verb.PUT and a.get("at") == "range":
        return _range_args(a)
    if verb is Verb.PUT and _strs(a, "text", "at") and a["at"] in _PUT_AT:
        op = _PUT_AT[a["at"]]
        return {"op": op, "text": a["text"]} if op == "set" else {"op": op, "text": a["text"], "at": a["at"]}
    if verb is Verb.KEYS and _strs(a, "combo"):
        return {"op": "keys", "combo": a["combo"]}
    scroll = verb is Verb.SCROLL and set(a) == {"direction", "amount"}
    if scroll and type(a["direction"]) is str and type(a["amount"]) is int:
        return {"op": "scroll", "direction": a["direction"], "amount": a["amount"]}
    if verb is Verb.PICK and _strs(a, "item"):
        return {"op": "pick", "item": a["item"]}
    if verb is Verb.LAUNCH and _strs(a, "app"):
        bundle, _ = launch_target(action, ctx)
        return {"op": "launch", "bundle_id": bundle} if bundle else None
    return None


def _range_args(a: dict[str, Any]) -> dict[str, Any] | None:
    """F063 (docs/sprints/F063.md § 0.2, Rev 2 V8): the undo's `put … at range`, only in its exact shape:
    a non-empty range whose length is exactly `expect`'s UTF-16 length. Anything else: no act body."""
    if set(a) != {"text", "at", "location", "length", "expect"}:
        return None
    text, expect, location, length = a["text"], a["expect"], a["location"], a["length"]
    if (
        type(text) is not str
        or type(expect) is not str
        or type(location) is not int
        or type(length) is not int
    ):
        return None
    if location < 0 or length < 1 or len(expect.encode("utf-16-le", "surrogatepass")) // 2 != length:
        return None
    return {"op": "replace_range", "text": text, "location": location, "length": length, "expect": expect}


def _ask(resolver: Any, method: str, *args: object) -> object:
    try:
        return getattr(resolver, method)(*args)
    except Exception:
        return None


def _target(action: Action, ctx: GateContext) -> dict[str, str] | bool | None:
    """The {ref, fingerprint} target, None for no target, False when it can't be derived."""
    if action.target is None:
        return False if action.verb in TARGETED else None
    if action.verb not in TARGETED and action.verb is not Verb.SCROLL:
        return False
    fingerprint = _ask(ctx.resolver, "fingerprint", action.target)
    if type(fingerprint) is not str or not FINGERPRINT.fullmatch(fingerprint):
        return False
    return {"ref": action.target, "fingerprint": fingerprint}


def _focus_fp(action: Action, ctx: GateContext) -> str | None:
    """F049: the focused row the gate judged, for verbs that type at the focus (keys, put); None when the
    gate saw no single fresh focus (stale, none, several), and for every other verb. Checked per key.
    ADR 0056: a put whose turn focus went stale (an earlier act this turn) takes the focus its own step check
    re-bound: the put's target, seen as the one focused element in a fresh observation. F194 (ADR 0062): a
    keys action judged on a fresh focus takes that focus's fingerprint."""
    if action.verb not in (Verb.KEYS, Verb.PUT):
        return None
    rebound = _ask(ctx.resolver, "keys_focus", action) if action.verb is Verb.KEYS else None
    if type(rebound) is str:
        fingerprint: object = rebound
    elif (
        _ask(ctx.resolver, "focused") is not None and getattr(ctx.resolver, "focus_stale", False) is not True
    ):
        fingerprint = _ask(ctx.resolver, "focused_fingerprint")  # a stale view's focus is another's re-bind
    elif action.verb is Verb.PUT:
        fingerprint = _ask(ctx.resolver, "put_focus", action)
    else:
        return None
    return fingerprint if type(fingerprint) is str and FINGERPRINT.fullmatch(fingerprint) else None


def act_body(decision: GateDecision, action: Action, ctx: GateContext) -> dict[str, Any] | None:
    args = _wire_args(action, ctx)
    target = _target(action, ctx)
    gen = _ask(ctx.resolver, "table_gen")
    if args is None or target is False or type(gen) is not int or not 0 <= gen <= INT64_MAX:
        return None
    if args["op"] == "launch":
        app = {"bundle_id": args["bundle_id"], "pid": None}
    elif action.app.pid is None:
        return None
    else:
        app = {"bundle_id": action.app.bundle_id, "pid": action.app.pid}
    return {"action_id": str(decision.action_id), "decision_id": decision.decision_id, "live": True,
            "app": app, "gen": gen, "target": target, "focus_fp": _focus_fp(action, ctx),
            "args": args}  # fmt: skip


def remember(decision: GateDecision, action: Action, ctx: GateContext, epoch: int) -> None:
    """Record a Live decision that may lead to input, under the key epoch read when decide() started.
    Never raises: no record means no ticket."""
    if decision.mode is not Mode.LIVE or decision.outcome not in TICKETED:
        return
    try:
        digest = action_digest(action)
        cu = getattr(ctx.resolver, "cu_step", None) is not None
        body = None if cu else act_body(decision, action, ctx)
        if body is not None:
            canonical_bytes(body)  # a lone surrogate or anything unwritable: no act body
        cu_input = cu_body.input_body(decision, action, ctx) if cu else None  # vision-core
        if cu_input is not None:
            canonical_bytes(cu_input)
    except Exception:
        return
    entry = ledger.Record(
        digest=digest, action_id=str(decision.action_id), agent_id=str(decision.agent.id),
        bundle_id=decision.app.bundle_id, pid=decision.app.pid, mode=decision.mode.value,
        outcome=decision.outcome.value, epoch=epoch, act_body=body,
        app_target={"bundle_id": decision.app.bundle_id, "pid": decision.app.pid},
        focus=action.verb is Verb.BRING_FORWARD and type(action.app.pid) is int and not cu,  # F053
        input_body=cu_input,
    )  # fmt: skip
    ledger.record(decision.decision_id, entry)
