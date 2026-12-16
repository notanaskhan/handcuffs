"""Dispatcher (F019): every action goes through the gate; in this build nothing is ever sent.

Each event is emitted as two lines: a human line, then one JSON line. Rehearsal prints `planned:` with what
Live would do; any deny prints `denied: <rule id>`; a Live decision is `held` until gate tickets exist
(F037), which is also when the dispatcher first builds a wire act, from a GateTicket only. Screen and model
text is escaped and capped (core.printable); text typed into a secure field is redacted; element values are
never printed. The dispatcher does not dedupe: callers pass lines through the F011 ledger first.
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
WOULD = {
    Outcome.ALLOW: "would do",
    Outcome.CONFIRM_MUST: "would ask you first",
    Outcome.CONFIRM_HEADS_UP: "would give a heads-up",
}
HELD = "held: live input needs gate tickets (F037)"
LABEL_MAX, ARG_MAX, NAME_MAX, JSON_ARG_MAX = 80, 120, 40, 500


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
        if decision.outcome is Outcome.DENY and decision.rule_ids:
            return self._denied(action, ctx, decision, decision.rule_ids[0])
        if decision.mode is Mode.LIVE and decision.outcome in WOULD:
            self._out(f"{HELD}  {_human(action, ctx, redact=False)}", _record("held", action, ctx, decision))
            return Dispatched(decision, "held")
        if (
            decision.mode is Mode.REHEARSAL
            and decision.outcome is Outcome.REHEARSE
            and decision.would in WOULD
        ):
            words = WOULD[decision.would]
            self._out(f"planned: {_human(action, ctx, redact=False)}  ({words})",
                      _record("planned", action, ctx, decision))  # fmt: skip
            return Dispatched(decision, "planned")
        # An outcome or mode this build doesn't know: fail closed.
        return self._denied(action, ctx, decision, INTERNAL)

    def _denied(
        self, action: Action | None, ctx: Any, decision: GateDecision | None, rule: str
    ) -> Dispatched:
        redact = rule == SECURE
        human = (
            _human(action, ctx, redact=redact) if action is not None and isinstance(ctx, GateContext) else "?"
        )
        record = _record("denied", action, ctx, decision, rule=rule, redact=redact)
        self._out(f"denied: {rule}  {human}", record)
        return Dispatched(decision, "denied")

    def _out(self, human: str, record: dict[str, Any]) -> None:
        self._emit(human)
        self._emit(json.dumps(record, sort_keys=True, ensure_ascii=True, separators=(",", ":")))


def _keyed(action: object) -> bool:
    return (
        isinstance(action, Action)
        and action.turn is not None
        and type(action.line_no) is int
        and action.line_no >= 1
    )


def _arg(key: str, value: str | int, *, redact: bool, limit: int) -> str | int:
    if isinstance(value, int):
        return value
    if redact and key == "text":
        return f"<redacted {len(value)} chars>"
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _human(action: Action, ctx: GateContext, *, redact: bool) -> str:
    parts = [
        f"[{safe_text(action.agent.name, NAME_MAX)} · {safe_text(action.app.name, NAME_MAX)}]",
        action.verb.value,
    ]
    if action.verb is Verb.LAUNCH:
        bundle, _ = launch_target(action, ctx)
        parts.append(safe_text(bundle, ARG_MAX) if bundle else "(no allowed app by that name)")
        return " ".join(parts)
    if action.target is not None:
        target, ok = lookup(ctx.resolver, "resolve", action.target)
        label = (target.label or target.near or "") if ok and target is not None else "?"
        parts.append(safe_text(action.target, 16) + (f' "{safe_text(label, LABEL_MAX)}"' if label else ""))
    for key in sorted(action.args):
        value = _arg(key, action.args[key], redact=redact, limit=10_000)
        shown = (
            str(value)
            if isinstance(value, int) or value.startswith("<redacted")
            else f'"{safe_text(value, ARG_MAX)}"'
        )
        parts.append(f"{safe_text(key, 20)}={shown}")
    return " ".join(parts)


def _record(event: Event, action: Action | None, ctx: Any, decision: GateDecision | None, *, rule: str = "",
            redact: bool = False) -> dict[str, Any]:  # fmt: skip
    record: dict[str, Any] = {
        "event": event,
        "turn": action.turn if action else None,
        "line_no": action.line_no if action else None,
        "action_id": decision.action_id if decision else None,
        "decision_id": decision.decision_id if decision else None,
        "agent": action.agent.id if action else None,
        "app": action.app.bundle_id if action else None,
        "verb": action.verb.value if action else None,
        "target": action.target if action else None,
        "args": {k: _arg(k, v, redact=redact, limit=JSON_ARG_MAX) for k, v in action.args.items()}
        if action
        else {},
        "outcome": decision.outcome.value if decision else "deny",
        "would": decision.would.value if decision and decision.would else None,
        "rule_ids": list(decision.rule_ids) if decision and decision.rule_ids else ([rule] if rule else []),
    }
    if action is not None and action.verb is Verb.LAUNCH:
        record["launch_bundle_id"] = launch_target(action, ctx)[0] if isinstance(ctx, GateContext) else None
    return record
