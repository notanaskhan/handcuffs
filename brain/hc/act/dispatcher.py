"""Dispatcher (F019): every action goes through the gate; in this build nothing is ever sent.

Each event is emitted as two lines: a human line, then one JSON line. Rehearsal prints `planned:` with what
Live would do; any deny prints `denied: <rule id>`; a Live decision is `held` until gate tickets exist
(F037), which is also when the dispatcher first builds a wire act, from a GateTicket only. Every piece of
screen or model text is escaped and capped (core.printable). Typed text is redacted whenever the gate saw a
secure field or a credential anywhere in its rule ids, or when the outcome can't be trusted (gate error, bad
input); redaction is decided from the decision, never from the text. Element values are never printed.
The dispatcher does not dedupe: callers pass lines through the F011 ledger first.
"""

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from hc.core.action import Action, Verb
from hc.core.printable import safe_text
from hc.safety.gate import Gate, GateContext, GateDecision, GateInputError, Mode, Outcome
from hc.safety.hard_deny import SECURE, launch_target
from hc.safety.intent import lookup

Event = Literal["planned", "denied", "held"]
BAD_INPUT, INTERNAL = "gate.bad_input", "gate.internal_error"
CREDENTIAL = "always_confirm.credential"
NON_ENGLISH_FIELD = "always_confirm.non_english_field"  # e.g. an unmarked "Mot de passe" field (F038 review)
REDACTING = frozenset({SECURE, CREDENTIAL, NON_ENGLISH_FIELD, BAD_INPUT, INTERNAL})
WOULD = {
    Outcome.ALLOW: "would do",
    Outcome.CONFIRM_MUST: "would ask you first",
    Outcome.CONFIRM_HEADS_UP: "would give a heads-up",
}
HELD = "held: live input needs gate tickets (F037)"
LABEL_MAX, ARG_MAX, NAME_MAX, REF_MAX, JSON_ARG_MAX = 80, 120, 40, 16, 500


@dataclass(frozen=True, slots=True)
class Dispatched:
    decision: GateDecision | None
    event: Event
    sent: Literal[False] = False


class Dispatcher:
    def __init__(self, gate: Gate, *, emit: Callable[[str], None]) -> None:
        self._gate, self._emit = gate, emit

    async def dispatch(self, action: Action, ctx: GateContext) -> Dispatched:
        if not _keyed(action) or not isinstance(ctx, GateContext):
            return self._denied(action if isinstance(action, Action) else None, ctx, None, BAD_INPUT)
        try:
            decision = await self._gate.decide(action, ctx)
        except asyncio.CancelledError:
            raise
        except GateInputError:
            return self._denied(action, ctx, None, BAD_INPUT)
        except Exception:
            return self._denied(action, ctx, None, INTERNAL)
        if type(decision) is not GateDecision:
            return self._denied(action, ctx, None, INTERNAL)
        if decision.outcome is Outcome.DENY and decision.rule_ids:
            return self._denied(action, ctx, decision, decision.rule_ids[0])
        redact = _redacting(decision.rule_ids)
        if decision.mode is Mode.LIVE and decision.outcome in WOULD:
            human = f"{HELD}  {_human(action, ctx, redact)}"
            self._out(human, _record("held", action, ctx, decision, redact=redact))
            return Dispatched(decision, "held")
        rehearsed = decision.mode is Mode.REHEARSAL and decision.outcome is Outcome.REHEARSE
        if rehearsed and decision.would in WOULD:
            human = f"planned: {_human(action, ctx, redact)}  ({WOULD[decision.would]})"
            self._out(human, _record("planned", action, ctx, decision, redact=redact))
            return Dispatched(decision, "planned")
        # An outcome or mode this build doesn't know: fail closed.
        return self._denied(action, ctx, decision, INTERNAL)

    def _denied(
        self, action: Action | None, ctx: Any, decision: GateDecision | None, rule: str
    ) -> Dispatched:
        others = tuple(r for r in decision.rule_ids if r != rule) if decision else ()
        redact = _redacting((rule, *others))
        human = _human(action, ctx, redact) if action is not None and isinstance(ctx, GateContext) else "?"
        record = _record("denied", action, ctx, decision, redact=redact)
        record["outcome"], record["rule_ids"] = "deny", [rule, *others]
        self._out(f"denied: {rule}  {human}", record)
        return Dispatched(decision, "denied")

    def _out(self, human: str, record: dict[str, Any]) -> None:
        self._emit(human)
        self._emit(json.dumps(record, sort_keys=True, ensure_ascii=True, separators=(",", ":")))


def _keyed(action: object) -> bool:
    if not isinstance(action, Action) or action.turn is None:
        return False
    return type(action.line_no) is int and action.line_no >= 1


def _redacting(rule_ids: tuple[str, ...]) -> bool:
    return any(r in REDACTING for r in rule_ids)


def _redacted(key: str, value: str | int, redact: bool) -> bool:
    return redact and key == "text" and isinstance(value, str)


def _cap(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _human(action: Action, ctx: GateContext, redact: bool) -> str:
    who = f"[{safe_text(action.agent.name, NAME_MAX)} · {safe_text(action.app.name, NAME_MAX)}]"
    parts = [who, action.verb.value]
    if action.verb is Verb.LAUNCH:
        bundle, _ = launch_target(action, ctx)
        parts.append(safe_text(bundle, ARG_MAX) if bundle else "(no allowed app by that name)")
        return " ".join(parts)
    if action.target is not None:
        target, ok = lookup(ctx.resolver, "resolve", action.target)
        label = (target.label or target.near or "") if ok and target is not None else "?"
        shown = f' "{safe_text(label, LABEL_MAX)}"' if label else ""
        parts.append(safe_text(action.target, REF_MAX) + shown)
    for key in sorted(action.args):
        value = action.args[key]
        if _redacted(key, value, redact):
            shown = f"<redacted {len(str(value))} chars>"
        elif isinstance(value, int):
            shown = str(value)
        else:
            shown = f'"{safe_text(value, ARG_MAX)}"'
        parts.append(f"{safe_text(key, 20)}={shown}")
    return " ".join(parts)


def _json_args(action: Action, redact: bool) -> dict[str, str | int]:
    out: dict[str, str | int] = {}
    for key, value in action.args.items():
        if _redacted(key, value, redact):
            out[key] = f"<redacted {len(str(value))} chars>"
        else:
            out[key] = value if isinstance(value, int) else _cap(value, JSON_ARG_MAX)
    return out


def _record(
    event: Event, action: Action | None, ctx: Any, decision: GateDecision | None, *, redact: bool
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "event": event,
        "turn": action.turn if action else None,
        "line_no": action.line_no if action else None,
        "action_id": decision.action_id if decision else None,
        "decision_id": decision.decision_id if decision else None,
        "agent": action.agent.id if action else None,
        "app": action.app.bundle_id if action else None,
        "verb": action.verb.value if action else None,
        "target": _cap(action.target, REF_MAX) if action and action.target is not None else None,
        "args": _json_args(action, redact) if action else {},
        "outcome": decision.outcome.value if decision else "deny",
        "would": decision.would.value if decision and decision.would else None,
        "rule_ids": list(decision.rule_ids) if decision else [],
    }
    if action is not None and action.verb is Verb.LAUNCH:
        record["launch_bundle_id"] = launch_target(action, ctx)[0] if isinstance(ctx, GateContext) else None
    return record
