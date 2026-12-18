"""Shared fakes for the F037 gate-ticket tests: a Python reference verifier and a Live gate setup.

The reference verifier is written from the ADR 0009 spec, independently of hc.safety.tickets: it rebuilds
the MAC input from a decoded wire message and compares in constant time.
"""

import asyncio
import hashlib
import hmac
from typing import Any

from hc.core.action import Action, Verb
from hc.core.canonical import canonical_bytes
from hc.core.claims import ClaimRegistry
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.safety.gate import Gate, GateContext, GateDecision, Mode, Outcome, StageResult
from hc.safety.intent import TargetInfo

AGENT = AgentRef(id=AgentId("agt_1"), name="Ada")
OTHER = AgentRef(id=AgentId("agt_2"), name="Bo")
NOTES = AppRef(bundle_id="com.apple.Notes", pid=10, name="Notes")
TURN = TurnId("trn_1")
FP = "fp_0123456789abcdef"
FP2 = "fp_fedcba9876543210"


class Table:
    """A resolver that also knows the table generation and each element's fingerprint (echoed in act)."""

    def __init__(self, gen: int = 7, **fingerprints: str) -> None:
        self.gen = gen
        self.fps = {"e1": FP, "e3": FP2, **fingerprints}
        self.targets = {"e1": TargetInfo("AXButton", "Open"), "e3": TargetInfo("AXTextField", "Title")}

    def resolve(self, ref: str) -> TargetInfo | None:
        return self.targets.get(ref)

    def focused(self) -> TargetInfo | None:
        return None

    def table_gen(self) -> int:
        return self.gen

    def fingerprint(self, ref: str) -> str | None:
        return self.fps.get(ref)


class Fixed:
    """A gate stage with a fixed outcome."""

    def __init__(self, outcome: Outcome, rule: str = "always_confirm.send") -> None:
        self.result = StageResult(outcome, () if outcome is Outcome.ALLOW else (rule,))

    def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        return self.result


def claims_for(agent: AgentRef = AGENT, app: AppRef = NOTES) -> ClaimRegistry:
    claims = ClaimRegistry()
    claims.claim(agent, app)
    return claims


def live_ctx(claims: ClaimRegistry | None = None, mode: Mode = Mode.LIVE, **kw: Any) -> GateContext:
    return GateContext(resolver=kw.pop("resolver", Table()), mode=mode, ui_language="en",
                       allowed_apps=(NOTES,), claims=claims or claims_for(), **kw)  # fmt: skip


def act(verb: Verb = Verb.TAP, target: str | None = "e1", **args: str | int) -> Action:
    return Action(id=ActionId.new(), agent=AGENT, app=NOTES, verb=verb, target=target, args=args, turn=TURN,
                  line_no=1)  # fmt: skip


def focus_act(app: AppRef = NOTES) -> Action:
    """F053: the runtime-only focus-change action a bring-forward ticket is minted from."""
    return Action(id=ActionId.new(), agent=AGENT, app=app, verb=Verb.BRING_FORWARD, turn=TURN, line_no=1)


def decide(action: Action, outcome: Outcome = Outcome.ALLOW, ctx: GateContext | None = None) -> GateDecision:
    return asyncio.run(adecide(action, outcome, ctx))


async def adecide(
    action: Action, outcome: Outcome = Outcome.ALLOW, ctx: GateContext | None = None
) -> GateDecision:
    return await Gate([Fixed(outcome)]).decide(action, ctx or live_ctx())


def mac_input(message: dict[str, Any]) -> bytes:
    body = {k: v for k, v in message["body"].items() if k != "ticket"}
    return canonical_bytes({"v": 1, "type": message["type"], "agent": message["agent"], "body": body})


def reference_verify(key_hex: str, message: dict[str, Any]) -> bool:
    ticket = message.get("body", {}).get("ticket")
    if not isinstance(ticket, str) or len(ticket) != 64:
        return False
    want = hmac.new(bytes.fromhex(key_hex), mac_input(message), hashlib.sha256).hexdigest()
    return hmac.compare_digest(want.encode("ascii"), ticket.encode("ascii"))


def wire_message(ticket: Any) -> dict[str, Any]:
    """The decoded wire object a GateTicket stands for (envelope fields the MAC doesn't cover left out)."""
    return {"type": ticket.kind, "agent": ticket.agent, "body": {**ticket.body(), "ticket": ticket.ticket}}


def decided(d: GateDecision) -> Action:
    """The default `act()` Action under `d`'s action id: what a confirm card for `d` shows (F138).
    Only for decisions made from a default `act()` (tap e1, no args), so the digest matches the gate's."""
    return Action(id=d.action_id, agent=d.agent, app=d.app, verb=Verb.TAP, target="e1", turn=TURN, line_no=1)
