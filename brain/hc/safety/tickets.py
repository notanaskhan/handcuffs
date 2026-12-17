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
import secrets
import threading
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import fields, is_dataclass
from typing import Any, Final, Literal, NoReturn

from hc.core.action import Action
from hc.core.canonical import canonical_bytes
from hc.core.claims import ClaimRegistry
from hc.safety import ledger
from hc.safety.gate import GateDecision, Mode, Outcome, allowed_live
from hc.safety.ticket_body import action_digest

MAC_VERSION: Final = 1
KEY_BYTES: Final = 32
WAIT_MS_MAX: Final = 2000
Kind = Literal["act", "bring_forward"]
KINDS: Final = ("act", "bring_forward")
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


def _claim_held(claims: object, d: GateDecision) -> bool:
    if type(claims) is not ClaimRegistry:
        return False
    try:
        holder = claims.holder(d.app.bundle_id)
    except Exception:
        return False
    return holder is not None and holder.id == d.agent.id


_APPROVED_FIELDS = ("action_id", "decision_id")


def _approval_ids(decision: object, approved: object) -> GateDecision:
    """The decision, if it is a gate-made Live confirm and `approved` is exactly an Approved for it."""
    if (
        type(decision) is not GateDecision
        or decision.mode is not Mode.LIVE
        or decision.outcome not in _CONFIRMS
    ):
        _fail("not a Live confirm decision")
    entry = ledger.peek(decision.decision_id)
    if not _matches(entry, decision) or entry is None or entry.epoch != ledger.epoch():
        _fail("not a decision the gate made in this session")
    kind = type(approved)
    if kind.__name__ != "Approved" or not is_dataclass(approved):
        _fail("not an approval")
    if tuple(f.name for f in fields(approved)) != _APPROVED_FIELDS:
        _fail("not an approval")
    action_id, decision_id = getattr(approved, "action_id", None), getattr(approved, "decision_id", None)
    if not isinstance(action_id, str) or not isinstance(decision_id, str):
        _fail("not an approval")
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
    if not _still(still_valid):
        _fail("stopped since the approval")
    if not _claim_held(claims, d):
        _fail("the app claim moved")
    made = ConfirmedDecision(d, claims, current, still_valid, _token=_MINT_TOKEN)
    _register(made)
    return made


# Every ConfirmedDecision `confirmed()` made, by (decision_id, epoch, id): the object itself is held, so
# its id can't be recycled. `issue` accepts only an object found here, and takes it out before minting.
# An object built with __new__ + object.__setattr__ is never here (security re-check).
_CONFIRMED_MAX: Final = 1024
_confirmed_lock = threading.Lock()
_confirmed: OrderedDict[tuple[str, int, int], ConfirmedDecision] = OrderedDict()


def _confirmed_key(made: ConfirmedDecision) -> tuple[str, int, int] | None:
    try:
        decision_id, epoch = made.decision.decision_id, made.epoch
    except AttributeError:
        return None
    if type(decision_id) is not str or type(epoch) is not int:
        return None
    return (decision_id, epoch, id(made))


def _register(made: ConfirmedDecision) -> None:
    key = _confirmed_key(made)
    if key is None:
        _fail("not a confirmed decision")
    with _confirmed_lock:
        _confirmed[key] = made
        while len(_confirmed) > _CONFIRMED_MAX:
            _confirmed.popitem(last=False)


def _registered(made: ConfirmedDecision, *, take: bool) -> bool:
    key = _confirmed_key(made)
    if key is None:
        return False
    with _confirmed_lock:
        if _confirmed.get(key) is not made:
            return False
        if take:
            del _confirmed[key]
        return True


def _forget_confirmed() -> None:
    with _confirmed_lock:
        _confirmed.clear()


def _still(check: object) -> bool:
    try:
        return callable(check) and check() is True
    except Exception:
        return False


class TicketKeys(_Frozen):
    """The per-session key. Held only here; `new_session` is the server's hello provider."""

    __slots__ = ("_key", "_random")
    _key: bytes | None
    _random: Callable[[int], bytes]

    def __init__(self, random_bytes: Callable[[int], bytes] = secrets.token_bytes) -> None:
        self._set(_key=None, _random=random_bytes)

    def new_session(self) -> str:
        ledger.advance()  # decisions and approvals from the previous session can never be ticketed
        _forget_confirmed()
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
        _forget_confirmed()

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

    def issue(
        self, decision: GateDecision | ConfirmedDecision, action: Action, *, kind: Kind = "act",
        wait_ms: int | None = None,
    ) -> GateTicket:  # fmt: skip
        d = _decision(decision)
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
        if entry.epoch != ledger.epoch() or (
            type(decision) is ConfirmedDecision and decision.epoch != entry.epoch
        ):
            _fail("decided in another session")
        try:
            digest = action_digest(action)
        except TypeError, ValueError:
            _fail("the action can't be written canonically")
        if not hmac.compare_digest(digest, entry.digest):
            _fail("not the action the gate decided")
        if type(decision) is ConfirmedDecision and not _registered(decision, take=True):
            _fail("not a confirmed decision, or already ticketed")
        if ledger.take(d.decision_id, kind) is not entry:
            _fail("already ticketed")
        if kind == "act":
            if entry.act_body is None:
                _fail("no act for this action")
            body = dict(entry.act_body)
        else:
            body = {"action_id": d.action_id, "decision_id": d.decision_id, "app": dict(entry.app_target),
                    "wait_ms": wait_ms}  # fmt: skip
        data = mac_input(kind, d.agent.id, body)
        ticket = self._keys._mint(data)
        return GateTicket(kind, str(d.agent.id), canonical_bytes(body), ticket, _token=_MINT_TOKEN)

    def __repr__(self) -> str:
        return "TicketIssuer(<redacted>)"

    __str__ = __repr__


def _decision(decision: object) -> GateDecision:
    if type(decision) is ConfirmedDecision:
        if not _registered(decision, take=False):
            _fail("not a confirmed decision, or already ticketed")
        d = decision.decision
        if decision.epoch != ledger.epoch():
            _fail("confirmed in another session")
        if not _still(decision.still_valid):
            _fail("stopped since the approval")
        if d.outcome not in _CONFIRMS or not _claim_held(decision.claims, d):
            _fail("the app claim moved")
        return d
    if type(decision) is GateDecision and allowed_live(decision):
        return decision
    _fail("only an allowed Live decision or a confirmed one gets a ticket")
