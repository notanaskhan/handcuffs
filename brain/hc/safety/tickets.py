"""Gate tickets (F037, ADR 0009): HMAC-SHA256 over one canonical object, with a fresh key per session.

    ticket = hex(HMAC-SHA256(key, canonical({"v": 1, "type", "agent", "body": body without "ticket"})))

The key is 32 random bytes made by `TicketKeys.new_session()` once per authenticated client session (the
server's hello provider, wired by hc.session.tickets_wiring); the hex goes out in `hello_ok` and the bytes
stay here. A disconnect drops the key, so nothing can be minted until the next hello.

`TicketIssuer.issue()` is the only way to mint. It takes a GateDecision that the gate recorded
(hc.safety.ledger) and that `allowed_live()` passes, or a ConfirmedDecision, which only `confirmed()` makes
from the ConfirmQueue's own approval (hc.session.confirm). The decision record is consumed once per message
type; the Action must be the one the gate evaluated (digest); the body is the one safety derived at decide
time (hc.safety.ticket_body), never caller wire args; a confirmed decision re-checks the app claim.

Security review: decisions, approvals and confirmed decisions belong to one key epoch (hc.safety.ledger);
a new or dropped key ends them. A confirm needs a one-shot approval recorded by the ConfirmQueue
(`approve`) and consumed by `confirmed`, and a ConfirmedDecision dies with a stop (`still_valid`). Checks
run against the record before it is consumed, so a forged decision can't burn the real one. TicketKeys
can't be copied or pickled. A ConfirmedDecision is accepted only if `confirmed()` made that exact
object, and only once.

Nothing here logs, and no repr, str or error message carries the key, a ticket or ids.
"""

import hashlib
import hmac
import json
import re
import secrets
from collections.abc import Callable, Mapping
from typing import Any, Final, Literal, NoReturn

from hc.core.action import Action
from hc.core.canonical import canonical_bytes
from hc.core.claims import ClaimRegistry
from hc.safety import ledger, ticket_kinds, ticket_registry
from hc.safety.gate import GateDecision, Mode, Outcome, allowed_live
from hc.safety.ticket_body import action_digest
from hc.safety.tiers import Tier, tier_for

MAC_VERSION: Final = 1
KEY_BYTES: Final = 32
WAIT_MS_MAX: Final = 2000
TICKET_TTL_NS: Final = 2_000_000_000  # F049 / ADR 0033: a ticket is good for 2 s of mach uptime after minting
_ARM_ID = re.compile(r"msg_[A-Za-z0-9_-]{8,64}")
_INT64_MAX: Final = 9223372036854775807
_TASK_SEQ_MAX: Final = 2147483647  # F185 v1.9 schema bound
Kind = Literal["act", "bring_forward", "input"]
KINDS: Final = ("act", "bring_forward", "input")  # vision-core: `input`, a computer-use action
_CONFIRMS = (Outcome.CONFIRM_MUST, Outcome.CONFIRM_HEADS_UP)
_MINT_TOKEN: Final = object()


class TicketError(Exception):
    """No ticket. Messages are fixed text: never a key, a ticket, ids or input."""


def _fail(why: str) -> NoReturn:
    raise TicketError(why) from None


def mac_input(kind: str, agent: str, body: Mapping[str, Any]) -> bytes:
    """The exact bytes the MAC covers (ADR 0009). Raises TicketError for anything unwritable."""
    if kind not in KINDS or not isinstance(agent, str) or "ticket" in body:
        _fail("not a ticketable message")
    try:
        return canonical_bytes({"v": MAC_VERSION, "type": kind, "agent": str(agent), "body": dict(body)})
    except TypeError, ValueError:
        _fail("the body can't be written canonically")


class _Frozen:
    __slots__ = ()

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("immutable")

    def _set(self, **values: object) -> None:
        for name, value in values.items():
            object.__setattr__(self, name, value)


class GateTicket(_Frozen):
    """A minted ticket and the exact body it binds. Only TicketIssuer.issue() can make one."""

    __slots__ = ("action_id", "agent", "body_bytes", "decision_id", "kind", "ticket")
    kind: Kind
    agent: str
    action_id: str
    decision_id: str
    body_bytes: bytes  # canonical body without "ticket"
    ticket: str

    def __init__(
        self, kind: Kind, agent: str, body_bytes: bytes, ticket: str, *, _token: object = None
    ) -> None:
        if _token is not _MINT_TOKEN:
            raise TypeError("GateTicket is minted by hc.safety.tickets only")
        body = json.loads(body_bytes)
        self._set(kind=kind, agent=agent, body_bytes=body_bytes, ticket=ticket,
                  action_id=body["action_id"], decision_id=body["decision_id"])  # fmt: skip

    def body(self) -> dict[str, Any]:
        """A fresh copy of the bound body (without the ticket)."""
        body: dict[str, Any] = json.loads(self.body_bytes)
        return body

    def __repr__(self) -> str:
        return f"GateTicket({self.kind}, ticket=<redacted>)"

    __str__ = __repr__


class LiveBinding(_Frozen):
    """F049 (ADR 0033): the Live period and the mint time a ticket is bound to. Built only by the
    dispatcher from LiveState's arm id and its clock; the issuer writes `arm_id` and `expires_ns` at mint.
    F185 (ADR 0051): and `task_seq`, the session's task epoch (1..2^31-1; `hc run` is 1)."""

    __slots__ = ("arm_id", "now_ns", "task_seq")
    arm_id: str
    now_ns: int
    task_seq: int

    def __init__(self, arm_id: str, now_ns: int, task_seq: int = 1) -> None:
        self._set(arm_id=arm_id, now_ns=now_ns, task_seq=task_seq)

    def __repr__(self) -> str:
        return "LiveBinding(<arm>)"


def _bound(binding: object) -> LiveBinding:
    """Validated before any record is consumed (Rev 2 V11): a bad binding never burns a decision."""
    if type(binding) is not LiveBinding:
        _fail("no Live binding")
    arm_id, now_ns = binding.arm_id, binding.now_ns
    if type(arm_id) is not str or not _ARM_ID.fullmatch(arm_id):
        _fail("no Live binding")
    if type(now_ns) is not int or not 0 <= now_ns <= _INT64_MAX - TICKET_TTL_NS:
        _fail("no Live binding")
    if type(binding.task_seq) is not int or not 1 <= binding.task_seq <= _TASK_SEQ_MAX:
        _fail("no Live binding")
    return binding


class ConfirmedDecision(_Frozen):
    """A gate-issued Live confirm decision the user approved. Only `confirmed()` can make one."""

    __slots__ = ("claims", "decision", "epoch", "still_valid")
    decision: GateDecision
    claims: ClaimRegistry
    epoch: int
    still_valid: Callable[[], bool]

    def __init__(
        self, decision: GateDecision, claims: ClaimRegistry, epoch: int, still_valid: Callable[[], bool], *,
        _token: object = None,
    ) -> None:  # fmt: skip
        if _token is not _MINT_TOKEN:
            raise TypeError("ConfirmedDecision is made by hc.safety.tickets.confirmed only")
        self._set(decision=decision, claims=claims, epoch=epoch, still_valid=still_valid)

    def __repr__(self) -> str:
        return f"ConfirmedDecision({self.decision.outcome.value})"


def _matches(entry: ledger.Record | None, d: GateDecision) -> bool:
    return (
        entry is not None
        and entry.action_id == d.action_id
        and entry.agent_id == d.agent.id
        and entry.bundle_id == d.app.bundle_id
        and entry.pid == d.app.pid
        and entry.mode == d.mode.value
        and entry.outcome == d.outcome.value
    )


def shows_decided_action(decision: GateDecision, action: Action) -> bool | None:
    """Whether a confirm card for `decision` shows exactly the Action the gate decided (F138).

    True: the gate's current-epoch record for this decision matches and has this action's digest. False: it
    is recorded but the action differs (a wiring bug: the caller raises). None: nothing to compare against
    (not recorded, Rehearsal, evicted, a stale epoch, a record that doesn't match the decision) or the digest
    can't be computed; the card is cancelled without asking, since no Yes could be ticketed anyway.
    """
    if type(decision) is not GateDecision or type(action) is not Action:
        return None
    entry = ledger.peek(decision.decision_id)
    if not _matches(entry, decision) or entry is None or entry.epoch != ledger.epoch():
        return None
    try:
        digest = action_digest(action)
    except Exception:
        return None
    return hmac.compare_digest(digest, entry.digest)


def _approval_ids(decision: object, approved: object) -> GateDecision:
    """The decision, if it is a gate-made Live confirm and `approved` is exactly an approval for it.

    A heads-up approval (Now or countdown expiry, F044) counts only for a heads-up decision (tier_for).
    """
    if (
        type(decision) is not GateDecision
        or decision.mode is not Mode.LIVE
        or decision.outcome not in _CONFIRMS
    ):
        _fail("not a Live confirm decision")
    entry = ledger.peek(decision.decision_id)
    if not _matches(entry, decision) or entry is None or entry.epoch != ledger.epoch():
        _fail("not a decision the gate made in this session")
    found = ticket_registry.approval_of(approved)
    if found is None:
        _fail("not an approval")
    action_id, decision_id, tier = found
    if tier is Tier.HEADS_UP and tier_for(decision) is not Tier.HEADS_UP:
        _fail("a heads-up approval for a decision that must wait for Yes")  # F044, Q6
    if action_id != decision.action_id or decision_id != decision.decision_id:
        _fail("the approval is for another decision")
    return decision


def approve(decision: GateDecision, approved: object) -> None:
    """The ConfirmQueue records the user's Yes for this decision (only session/confirm.py calls this)."""
    d = _approval_ids(decision, approved)
    ledger.record_approval(d.decision_id, str(d.action_id))


def confirmed(
    decision: GateDecision, approved: object, claims: ClaimRegistry, *, still_valid: Callable[[], bool]
) -> ConfirmedDecision:
    """Called only by the ConfirmQueue's resolution path (guardrail) with its own approval of `decision`.

    Consumes the one-shot approval `approve` recorded; `still_valid` is the queue's stop check, asked again
    when the ticket is issued.
    """
    d = _approval_ids(decision, approved)
    recorded = ledger.take_approval(d.decision_id)
    current = ledger.epoch()
    if recorded is None or recorded != (str(d.action_id), current):
        _fail("no approval recorded for this decision in this session")
    if not ticket_registry.still(still_valid):
        _fail("stopped since the approval")
    if not ticket_registry.claim_held(claims, d):
        _fail("the app claim moved")
    made = ConfirmedDecision(d, claims, current, still_valid, _token=_MINT_TOKEN)
    # issue() reads decision, claims, epoch and the stop check from this entry, never from the object.
    ticket_registry.register(made, d, claims, current, still_valid)
    return made


class TicketKeys(_Frozen):
    """The per-session key. Held only here; `new_session` is the server's hello provider."""

    __slots__ = ("_key", "_random")
    _key: bytes | None
    _random: Callable[[int], bytes]

    def __init__(self, random_bytes: Callable[[int], bytes] = secrets.token_bytes) -> None:
        self._set(_key=None, _random=random_bytes)

    def new_session(self) -> str:
        ledger.advance()  # decisions and approvals from the previous session can never be ticketed
        ticket_registry.forget()
        key = self._random(KEY_BYTES)
        if type(key) is not bytes or len(key) != KEY_BYTES:
            self._set(_key=None)
            _fail("no key")
        self._set(_key=key)
        return key.hex()

    def __reduce__(self) -> NoReturn:
        raise TypeError("TicketKeys can't be pickled")

    def __copy__(self) -> NoReturn:
        raise TypeError("TicketKeys can't be copied")

    def __deepcopy__(self, memo: object) -> NoReturn:
        raise TypeError("TicketKeys can't be copied")

    def on_session(self, event: object) -> None:
        """Server session hook: a disconnect forgets the key."""
        if getattr(event, "kind", None) == "disconnected":
            self.drop()

    def drop(self) -> None:
        self._set(_key=None)
        ledger.advance()
        ticket_registry.forget()

    def issuer(self) -> TicketIssuer:
        return TicketIssuer(self, _token=_MINT_TOKEN)

    def _ready(self) -> bool:
        return self._key is not None

    def _mint(self, data: bytes) -> str:
        key = self._key
        if key is None:
            _fail("no session key")
        return hmac.new(key, data, hashlib.sha256).hexdigest()

    def __repr__(self) -> str:
        return "TicketKeys(<redacted>)"

    __str__ = __repr__


class TicketIssuer(_Frozen):
    """Mints tickets with the current session key. Handed to the dispatcher (the only caller of issue)."""

    __slots__ = ("_keys",)
    _keys: TicketKeys

    def __init__(self, keys: TicketKeys, *, _token: object = None) -> None:
        if _token is not _MINT_TOKEN:
            raise TypeError("TicketIssuer comes from TicketKeys.issuer()")
        self._set(_keys=keys)

    def revoke_on_stop(self) -> None:
        """Stop (F034): every decision and approval made so far can never be ticketed; the key stays, so
        nothing changes for the client. Only a new session (and F036 re-arming) issues tickets again."""
        ledger.advance()
        ticket_registry.forget()

    def issue(
        self, decision: GateDecision | ConfirmedDecision, action: Action, *, binding: LiveBinding,
        kind: Kind = "act", wait_ms: int | None = None,
    ) -> GateTicket:  # fmt: skip
        live = _bound(binding)
        d, confirmed_epoch = _decision(decision)
        if type(action) is not Action or kind not in KINDS:
            _fail("bad request")
        if kind == "bring_forward" and (type(wait_ms) is not int or not 1 <= wait_ms <= WAIT_MS_MAX):
            _fail("bad wait")
        if not self._keys._ready():
            _fail("no session key")
        # Every check runs against the record before it is consumed: a forged decision or another action
        # under a real decision_id is refused without burning the real record.
        entry = ledger.peek(d.decision_id)
        if entry is None or not _matches(entry, d) or kind in entry.used:
            _fail("not a decision the gate made, or already ticketed")
        if entry.epoch != ledger.epoch() or (confirmed_epoch is not None and confirmed_epoch != entry.epoch):
            _fail("decided in another session")
        try:
            digest = action_digest(action)
        except TypeError, ValueError:
            _fail("the action can't be written canonically")
        if not hmac.compare_digest(digest, entry.digest):
            _fail("not the action the gate decided")
        if not ticket_kinds.allowed(entry, kind):
            _fail("not this kind of decision")  # F053: a focus decision mints bring_forward only, others act
        if confirmed_epoch is not None and ticket_registry.take(decision) is None:
            _fail("not a confirmed decision, or already ticketed")
        if ledger.take(d.decision_id, kind) is not entry:
            _fail("already ticketed")
        body = ticket_kinds.body(entry, kind, action_id=d.action_id, decision_id=d.decision_id,
                                 wait_ms=wait_ms)  # fmt: skip
        body["arm_id"], body["expires_ns"] = live.arm_id, live.now_ns + TICKET_TTL_NS
        body["task_seq"] = live.task_seq  # F185 (ADR 0051): the task epoch, under the MAC
        data = mac_input(kind, d.agent.id, body)
        ticket = self._keys._mint(data)
        return GateTicket(kind, str(d.agent.id), canonical_bytes(body), ticket, _token=_MINT_TOKEN)

    def __repr__(self) -> str:
        return "TicketIssuer(<redacted>)"

    __str__ = __repr__


def _decision(decision: object) -> tuple[GateDecision, int | None]:
    """(the decision, the confirmed epoch or None). A ConfirmedDecision's state comes from its registry
    entry only, so tampering with the object's attributes changes nothing."""
    if type(decision) is ConfirmedDecision:
        found = ticket_registry.lookup(decision)
        if found is None:
            _fail("not a confirmed decision, or already ticketed")
        d = found.decision
        if found.epoch != ledger.epoch():
            _fail("confirmed in another session")
        if not ticket_registry.still(found.still_valid):
            _fail("stopped since the approval")
        if d.outcome not in _CONFIRMS or not ticket_registry.claim_held(found.claims, d):
            _fail("the app claim moved")
        return d, found.epoch
    if type(decision) is GateDecision and allowed_live(decision):
        return decision, None
    _fail("only an allowed Live decision or a confirmed one gets a ticket")
