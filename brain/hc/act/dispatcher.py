"""Dispatcher (F019, F037): every action goes through the gate; in this build nothing is ever sent.

Each event is emitted as two lines: a human line, then one JSON line. Rehearsal prints `planned:` with what
Live would do; any deny prints `denied: <rule id>`. In Live, an allowed input action (or one the user
confirmed, `dispatch_confirmed`) becomes `ready`: the dispatcher asks safety for a gate ticket bound to the
Live period and a 2 s expiry (F049: `arm_id`, LiveBinding), builds the wire act from that GateTicket only (the
act producer guardrail) and puts it in the session's ActOutbox, the only Acts the server will write. The
dispatcher prints nothing for `ready`: hc.session.act_send sends it and prints `acting:` once the write
succeeded (F036 security review: no `ready:` line for an act that may never go out). Until F036 arms
Live (`armed`), and for every other Live outcome, the event is `held`. A ticket or wire failure denies
(`gate.ticket_refused`). The ticket itself is never printed. Every piece of
screen or model text is escaped and capped (core.printable). Typed text is redacted whenever the gate saw a
secure field or a credential anywhere in its rule ids, or when the outcome can't be trusted (gate error, bad
input); a fence-text deny (F047) also hides the pick item and keys combo. Redaction is decided from the
decision, never from the text. Element values are never printed.
The dispatcher does not dedupe: callers pass lines through the F011 ledger first.
"""

import asyncio
import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from hc.act.bring_forward import BRING_WAIT_MS, message_from_ticket
from hc.core.action import Action, Verb
from hc.core.canonical import canonical_bytes
from hc.core.catalog import shown as shown_app
from hc.core.clock import Clock, SystemClock
from hc.core.printable import safe_text
from hc.safety.fence_text import FENCE_TEXT
from hc.safety.gate import Gate, GateContext, GateDecision, GateInputError, Mode, Outcome
from hc.safety.hard_deny import CREDENTIAL as DENY_CREDENTIAL
from hc.safety.hard_deny import SECURE, launch_app, launch_target
from hc.safety.intent import lookup
from hc.safety.stopped import STOPPED
from hc.safety.tickets import ConfirmedDecision, GateTicket, Kind, LiveBinding, TicketError, TicketIssuer
from hc.wire.act import ActBody
from hc.wire.codec import Act, BringForward, Input
from hc.wire.common import Point
from hc.wire.cu import InputBody
from hc.wire.outbox import ActOutbox

Event = Literal["planned", "denied", "held", "ready", "acting"]
BAD_INPUT, INTERNAL, TICKET = "gate.bad_input", "gate.internal_error", "gate.ticket_refused"
INPUT_VERBS = frozenset({Verb.TAP, Verb.PUT, Verb.KEYS, Verb.SCROLL, Verb.PICK, Verb.LAUNCH, Verb.FILE,
                         Verb.INTEGRATION})  # fmt: skip
CREDENTIAL = "always_confirm.credential"
NON_ENGLISH_FIELD = "always_confirm.non_english_field"  # e.g. an unmarked "Mot de passe" field (F038 review)
REDACTING = frozenset({SECURE, CREDENTIAL, DENY_CREDENTIAL, NON_ENGLISH_FIELD, BAD_INPUT, INTERNAL,
                       FENCE_TEXT})  # fmt: skip
REDACTING_NOTES = frozenset({f"note:{NON_ENGLISH_FIELD}"})  # F187: a just-runs foreign field still hides
WOULD = {
    Outcome.ALLOW: "would do",
    Outcome.CONFIRM_MUST: "would ask you first",
    Outcome.CONFIRM_HEADS_UP: "would give a heads-up",
}
HELD = "held: live input needs gate tickets (F037)"
FENCE_TEXT_NOTE = "(typed text matched handcuffs' screen-text fence marker; it is never typed)"
# F063: an undo's `expect` is text the agent typed; ADR 0079: file and folder names (a `file` step's paths,
# destination, new name, folder and card summary) are the user's own data: never printed or logged
# ADR 0085: an integration step's titles, places, notes, names, ids and times are the user's own data too
ALWAYS_REDACTED = frozenset({"expect", "paths", "dest", "name", "folder", "items", "summary", "title",
                             "collection", "location", "notes", "id", "start", "end", "due", "was_start",
                             "was_end"})  # fmt: skip
Redact = frozenset[str]  # the arg keys whose values are never printed for one decision
LABEL_MAX, ARG_MAX, NAME_MAX, REF_MAX, JSON_ARG_MAX = 80, 120, 40, 16, 500


@dataclass(frozen=True, slots=True)
class Dispatched:
    decision: GateDecision | None
    event: Event
    sent: bool = False  # F049: True only once hc.session.act_send wrote the act
    act: Act | None = None  # `ready` only: the wire act, built from `ticket`, in the outbox
    ticket: GateTicket | None = None
    acting: tuple[str, str] | None = None  # `ready`: the human and JSON lines act_send prints after the write
    status: str | None = None  # F049: the act_result status (or a local "no_answer"), once sent
    reason: str | None = None  # F050: the act_result reason (a closed enum value), once sent
    bring: BringForward | None = None  # F053 `ready` only: the bring_forward from `ticket`, in the outbox
    return_us: int | None = None  # F053: bring_forward_done's return_us (not None: a focus change)
    act_us: int | None = None  # F061: the act_result's act_us, once sent (the outcome model reads it)
    via: str | None = None  # pointer-click (v1.13): the act_result's click-ladder rung, once sent (steps log)
    # F069: where the character cursor goes right before the write (the target's frame centre, set by the
    # session); not a gate input, not in the ticket or the act body; never in a repr or a log line.
    cursor: Point | None = field(default=None, repr=False)
    # F193 D1 (Rev 1 M5): a launch's bundle id as the gate resolved it (the same `launch_target` value as the
    # record's `launch_bundle_id`); the task moves only when the sent act's bundle id equals it.
    launch_bundle_id: str | None = None
    input: Input | None = None  # vision-core `ready` only: the computer-use input from `ticket` (outbox)


def _no_arm() -> str | None:
    return None


def _never() -> bool:
    return False


class Dispatcher:
    def __init__(
        self,
        gate: Gate,
        *,
        emit: Callable[[str], None],
        tickets: TicketIssuer | None = None,
        armed: Callable[[], bool] = _never,
        clock: Clock | None = None,
        stopped: Callable[[], bool],
        outbox: ActOutbox | None = None,
        arm_id: Callable[[], str | None] = _no_arm,
        task_seq: int = 1,
    ) -> None:
        """`armed` says whether Live input is armed (F036); until then every Live decision is held.
        `stopped` (F034) is the session's stop state: checked right after `decide` returns and again as
        the first step of `_ready`, so no ticket or act is made once a stop is observed. `task_seq` (F185,
        ADR 0051): the task epoch every ticket binds (the client refuses it after a `task_cancel`)."""
        self._gate, self._emit, self._tickets, self._armed = gate, emit, tickets, armed
        self._task_seq = task_seq
        self._stopped = stopped
        self._clock = clock or SystemClock()
        # F049: where acts go (the server's outbox in a run; a private one otherwise, which nothing sends) and
        # the Live period every ticket binds.
        self._outbox, self._arm_id = outbox if outbox is not None else ActOutbox(), arm_id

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
        if self._is_stopped():  # a stop that landed while the gate (or a decision model) was deciding
            return self._denied(action, ctx, decision if type(decision) is GateDecision else None, STOPPED)
        if type(decision) is not GateDecision:
            return self._denied(action, ctx, None, INTERNAL)
        if decision.outcome is Outcome.DENY and decision.rule_ids:
            return self._denied(action, ctx, decision, decision.rule_ids[0])
        redact = _redacting((*decision.rule_ids, *decision.reasons))
        if decision.mode is Mode.LIVE and decision.outcome is Outcome.ALLOW and self._live_ready(action):
            return self._ready(decision, decision, action, ctx, redact)
        if decision.mode is Mode.LIVE and decision.outcome in WOULD:
            human = f"{HELD}  {_human(action, ctx, redact)}"
            self._out(human, _record("held", action, ctx, decision, redact=redact))
            return Dispatched(decision, "held")
        rehearsed = decision.mode is Mode.REHEARSAL and decision.outcome is Outcome.REHEARSE
        if rehearsed and decision.would in WOULD:
            shown = _would_bring(action) if action.verb is Verb.BRING_FORWARD else _human(action, ctx, redact)
            human = f"planned: {shown}  ({WOULD[decision.would]})"
            self._out(human, _record("planned", action, ctx, decision, redact=redact))
            return Dispatched(decision, "planned", launch_bundle_id=_launched(action, ctx))
        # An outcome or mode this build doesn't know: fail closed.
        return self._denied(action, ctx, decision, INTERNAL)

    async def dispatch_confirmed(
        self, grant: ConfirmedDecision, action: Action, ctx: GateContext
    ) -> Dispatched:
        """A decision the user approved through the ConfirmQueue (F043): ticket it and build the act."""
        if type(grant) is not ConfirmedDecision or not _keyed(action) or not isinstance(ctx, GateContext):
            return self._denied(action if isinstance(action, Action) else None, ctx, None, BAD_INPUT)
        decision = grant.decision
        if decision.action_id != action.id:
            return self._denied(action, ctx, decision, BAD_INPUT)
        redact = _redacting((*decision.rule_ids, *decision.reasons))
        if not self._live_ready(action):
            record = _record("held", action, ctx, decision, redact=redact)
            self._out(f"{HELD}  {_human(action, ctx, redact)}", record)
            return Dispatched(decision, "held")
        return self._ready(decision, grant, action, ctx, redact)

    def revoke_tickets(self) -> None:
        """Stop (F034): no decision or approval made so far can ever be ticketed. Session.halt's first
        step after the latch."""
        if self._tickets is not None:
            self._tickets.revoke_on_stop()

    def _is_stopped(self) -> bool:
        try:
            return self._stopped() is not False
        except Exception:
            return True  # fail closed

    def armed_now(self) -> bool:
        """F179 (c): whether Live is armed right now (the session's wait barrier asks); fails closed."""
        try:
            return self._armed() is True
        except Exception:
            return False

    def _live_ready(self, action: Action) -> bool:
        if self._tickets is None or action.verb not in INPUT_VERBS | {Verb.BRING_FORWARD}:
            return False
        try:
            return self._armed() is True
        except Exception:
            return False

    def _ready(
        self, decision: GateDecision, grant: GateDecision | ConfirmedDecision, action: Action,
        ctx: GateContext, redact: Redact,
    ) -> Dispatched:  # fmt: skip
        assert self._tickets is not None
        if self._is_stopped():
            return self._denied(action, ctx, decision, STOPPED)
        bring = action.verb is Verb.BRING_FORWARD  # F053: a focus decision's one bring_forward ticket (hold)
        cu = getattr(ctx.resolver, "cu_step", None) is not None  # vision-core: a computer-use step
        message: Act | BringForward | Input
        try:
            now = self._clock.monotonic_ns()
            binding = LiveBinding(self._live_arm_id() or "", now, self._task_seq)
            kind: Kind = "input" if cu else "bring_forward" if bring else "act"
            ticket = self._tickets.issue(grant, action, binding=binding, kind=kind,
                                         wait_ms=BRING_WAIT_MS if bring else None)  # fmt: skip
            message_id = f"msg_{secrets.token_hex(12)}"
            if cu:
                message = _input_from_ticket(ticket, message_id, now)
            elif bring:
                message = message_from_ticket(ticket, message_id, now)
            else:
                message = _act_from_ticket(ticket, message_id, now)
            self._outbox.put(message)
        except TicketError, ValueError, TypeError:  # pydantic's ValidationError is a ValueError
            return self._denied(action, ctx, decision, TICKET)
        record = _json(_record("acting", action, ctx, decision, redact=redact))
        if isinstance(message, BringForward):  # disclosed by act_send before the write (F053)
            acting = (disclosure(action), record)
            return Dispatched(decision, "ready", bring=message, ticket=ticket, acting=acting)
        acting = (f"acting: {_human(action, ctx, redact)}", record)
        if isinstance(message, Input):
            return Dispatched(decision, "ready", ticket=ticket, acting=acting, input=message)
        return Dispatched(decision, "ready", act=message, ticket=ticket, acting=acting,
                          launch_bundle_id=_launched(action, ctx))  # fmt: skip

    def _live_arm_id(self) -> str | None:
        try:
            arm = self._arm_id()
        except Exception:
            return None
        return arm if type(arm) is str else None

    def _denied(
        self, action: Action | None, ctx: Any, decision: GateDecision | None, rule: str
    ) -> Dispatched:
        others = tuple(r for r in decision.rule_ids if r != rule) if decision else ()
        redact = _redacting((rule, *others, *(decision.reasons if decision else ())))
        human = _human(action, ctx, redact) if action is not None and isinstance(ctx, GateContext) else "?"
        record = _record("denied", action, ctx, decision, redact=redact)
        record["outcome"], record["rule_ids"] = "deny", [rule, *others]
        note = f"  {FENCE_TEXT_NOTE}" if rule == FENCE_TEXT else ""  # F036 (F047 evaluation): say why
        self._out(f"denied: {rule}  {human}{note}", record)
        return Dispatched(decision, "denied")

    def _out(self, human: str, record: dict[str, Any]) -> None:
        self._emit(human)
        self._emit(_json(record))


def _json(record: dict[str, Any]) -> str:
    return json.dumps(record, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def _act_from_ticket(ticket: GateTicket, message_id: str, ts_ns: int) -> Act:
    """The only place an Act is built: the body safety bound plus its ticket, validated strictly."""
    if type(ticket) is not GateTicket or ticket.kind != "act":
        raise TicketError("not an act ticket")
    body = ActBody.model_validate({**ticket.body(), "ticket": ticket.ticket}, strict=True)
    if canonical_bytes(body.model_dump(mode="json", exclude={"ticket"})) != ticket.body_bytes:
        raise TicketError("the wire body differs from the ticketed body")
    return Act(v=1, id=message_id, agent=ticket.agent, ts_ns=ts_ns, type="act", body=body)


def _input_from_ticket(ticket: GateTicket, message_id: str, ts_ns: int) -> Input:
    """vision-core: the only place an Input is built: the body safety bound plus its ticket, strictly."""
    if type(ticket) is not GateTicket or ticket.kind != "input":
        raise TicketError("not an input ticket")
    body = InputBody.model_validate({**ticket.body(), "ticket": ticket.ticket}, strict=True)
    if canonical_bytes(body.model_dump(mode="json", exclude={"ticket"})) != ticket.body_bytes:
        raise TicketError("the wire body differs from the ticketed body")
    return Input(v=1, id=message_id, agent=ticket.agent, ts_ns=ts_ns, type="input", body=body)


def _launched(action: Action, ctx: GateContext) -> str | None:
    return launch_target(action, ctx)[0] if action.verb is Verb.LAUNCH else None


def _app(action: Action) -> str:
    return safe_text(action.app.name, NAME_MAX)


def _would_bring(action: Action) -> str:
    who = f"[{safe_text(action.agent.name, NAME_MAX)} · {_app(action)}]"
    return f"{who} would bring {_app(action)} forward until this task is done"


def disclosure(action: Action) -> str:
    """F053 (R5 wording): printed before a bring_forward is written, so no focus change is unannounced."""
    app = _app(action)
    return (f"bringing {app} forward until this task is done; your typing goes to {app} — touching the "
            "keyboard or mouse ends the task after the current step (focus change)")  # fmt: skip


def _keyed(action: object) -> bool:
    if not isinstance(action, Action) or action.turn is None:
        return False
    return type(action.line_no) is int and action.line_no >= 1


def _redacting(rule_ids: tuple[str, ...]) -> Redact:
    """The arg keys to redact: typed text for REDACTING rules; a fence-text deny also hides the pick item
    and the keys combo it checked (they may hold the session's fence tag, F047)."""
    keys: set[str] = set(ALWAYS_REDACTED)
    if any(r in REDACTING or r in REDACTING_NOTES for r in rule_ids):
        keys.add("text")
    if FENCE_TEXT in rule_ids:
        keys |= {"item", "combo"}
    return frozenset(keys)


def _redacted(key: str, value: str | int, redact: Redact) -> bool:
    return key in redact and isinstance(value, str)


def _cap(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _human(action: Action, ctx: GateContext, redact: Redact) -> str:
    who = f"[{safe_text(action.agent.name, NAME_MAX)} · {safe_text(action.app.name, NAME_MAX)}]"
    parts = [who, action.verb.value]
    if action.verb is Verb.LAUNCH:  # F192 D10: the gate's one resolved app, never the planner's name
        app = launch_app(action, ctx)
        return f"{who} open {shown_app(app) if app is not None else '(no app by that name)'}"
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


def _json_args(action: Action, redact: Redact) -> dict[str, str | int]:
    out: dict[str, str | int] = {}
    for key, value in action.args.items():
        if _redacted(key, value, redact):
            out[key] = f"<redacted {len(str(value))} chars>"
        else:
            out[key] = value if isinstance(value, int) else _cap(value, JSON_ARG_MAX)
    return out


def _record(
    event: Event, action: Action | None, ctx: Any, decision: GateDecision | None, *, redact: Redact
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
