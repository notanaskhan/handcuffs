"""Parsed command -> Action (plan.md 4.2). Carries (turn, line_no), the dedupe key the F011 ledger uses
before anything is dispatched. Never sets an intent: the gate classifies every action itself."""

from hc.core.action import Action
from hc.core.ids import ActionId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.lang.parser import Command


def to_action(command: Command, *, agent: AgentRef, app: AppRef, turn: TurnId) -> Action:
    if not isinstance(command, Command):
        raise TypeError("to_action takes a parsed Command")
    if not isinstance(turn, TurnId):
        raise TypeError("turn must be a TurnId")
    if type(command.line_no) is not int or command.line_no < 1:
        raise ValueError("line_no must be >= 1")
    return Action(id=ActionId.new(), agent=agent, app=app, verb=command.verb, args=command.args,
                  target=command.target, turn=turn, line_no=command.line_no)  # fmt: skip
