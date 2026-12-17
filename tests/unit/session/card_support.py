"""F138 card-test helpers: requests built from real Actions; cards captured through a real ConfirmQueue."""

import asyncio
from typing import Any

from hc.core.action import Action, Verb
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.safety.tiers import Tier
from hc.session.confirm import ConfirmQueue
from hc.session.confirm_types import ConfirmRequest
from unit.session.support import FakeAsyncClock, ScriptedPrompter

ADA = AgentRef(id=AgentId("agt_ada"), name="Ada")
NOTES = AppRef(bundle_id="com.apple.Notes", pid=10, name="Notes")


def card_request(verb: Verb, target: str | None, label: str, rules: tuple[str, ...], *,
                 tier: Tier = Tier.MUST, agent_ref: AgentRef = ADA, app_ref: AppRef = NOTES,
                 **args: Any) -> ConfirmRequest:  # fmt: skip
    agent, app = agent_ref, app_ref
    action = Action(id=ActionId("act_1"), agent=agent, app=app, verb=verb, target=target, args=args)
    return ConfirmRequest(agent=agent, app=app, target_label=label, action=action, action_id=action.id,
                          decision_id="dec_1", rule_ids=rules, turn_id=TurnId("trn_1"),
                          tier=tier)  # fmt: skip


def shown_card(request: ConfirmRequest) -> str:
    """The card a real ConfirmQueue hands the prompter (show(80)); the answer declines."""

    async def run() -> str:
        prompter = ScriptedPrompter([b"n\n"])
        await ConfirmQueue(prompter, clock=FakeAsyncClock()).submit(request)
        assert len(prompter.shown) == 1
        return prompter.shown[0]

    return asyncio.run(run())
