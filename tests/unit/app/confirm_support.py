"""F153 test support: fixed confirm requests (the shared fixtures are built from these) and a recorder for the
lines the AppPrompter sends to the app."""

import json
from typing import Any

from hc.app.confirm_messages import ConfirmReply, ConfirmView
from hc.core.action import Action, Verb
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.safety.tiers import Tier
from hc.session.confirm_types import ConfirmRequest

CARD = "cnf_A1b2C3d4E5f6G7h8J9k0"
TASK = "tsk_A1b2C3d4E5f6G7h8"
ADA = AgentRef(id=AgentId("agt_ada"), name="Ada")
TEXTEDIT = AppRef(bundle_id="com.apple.TextEdit", pid=42, name="TextEdit")
REVERSIBLE = "risk.reversible_change"


def make(verb: Verb, args: dict[str, Any], *, target: str | None = "e7", n: int = 1,
         rule_ids: tuple[str, ...] = ("always_confirm.send",), tier: Tier = Tier.MUST,
         label: str = "Message body", agent: AgentRef = ADA, app: AppRef = TEXTEDIT,
         turn: str = "trn_1") -> ConfirmRequest:  # fmt: skip
    action = Action(id=ActionId(f"act_{n}"), agent=agent, app=app, verb=verb, target=target, args=args)
    return ConfirmRequest(agent=agent, app=app, target_label=label, action=action,
                          action_id=ActionId(f"act_{n}"), decision_id=f"dec_{n}", rule_ids=rule_ids,
                          turn_id=TurnId(turn), tier=tier)  # fmt: skip


def put_request(n: int = 1, text: str = "Hi Bob,\nsee you at 5", **kw: Any) -> ConfirmRequest:
    rules = ("always_confirm.send", "always_confirm.newline")
    return make(Verb.PUT, {"text": text, "at": "end"}, n=n, rule_ids=rules, **kw)


def heads_up_request(n: int = 1, **kw: Any) -> ConfirmRequest:
    return make(Verb.TAP, {}, n=n, rule_ids=(REVERSIBLE,), tier=Tier.HEADS_UP, label="Archive", **kw)


def launch_request(n: int = 1) -> ConfirmRequest:
    return make(
        Verb.LAUNCH, {"app": "TextEdit"}, target=None, n=n, rule_ids=("always_confirm.grant",), label=""
    )


def keys_request(combo: str, n: int = 1, **kw: Any) -> ConfirmRequest:
    return make(Verb.KEYS, {"combo": combo}, target=None, n=n, **kw)


class Lines:
    """What the prompter sent the app, decoded."""

    def __init__(self) -> None:
        self.raw: list[bytes] = []

    def __call__(self, line: bytes) -> None:
        self.raw.append(line)

    def messages(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = [json.loads(line) for line in self.raw]
        return out

    def types(self) -> list[str]:
        return [m["type"] for m in self.messages()]

    def shows(self) -> list[dict[str, Any]]:
        return [m["body"] for m in self.messages() if m["type"] == "confirm_show"]

    def closes(self) -> list[dict[str, Any]]:
        return [m["body"] for m in self.messages() if m["type"] == "confirm_close"]

    def card(self, i: int = -1) -> str:
        card: str = self.shows()[i]["card"]
        return card


def view(card: str, state: str = "shown") -> ConfirmView:
    return ConfirmView(card=card, state=state)  # type: ignore[arg-type]


def reply(
    card: str, answer: str = "yes", action_id: str = "act_1", decision_id: str = "dec_1"
) -> ConfirmReply:
    return ConfirmReply(card=card, action_id=action_id, decision_id=decision_id, answer=answer)  # type: ignore[arg-type]
