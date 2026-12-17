"""F053 (contract Rev 1 § 1.1, mutant M15/M23): `bring_forward` is a runtime-only verb. The planner's lines
can never produce it: the parser refuses it in any spelling, `to_action` refuses a Command carrying it,
and the planner prompt never names it."""

from types import MappingProxyType

import pytest

from hc.core.action import Verb
from hc.core.ids import AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.lang.actions import to_action
from hc.lang.parser import Command, ParseError, parse_line
from hc.observe.table import ElementTable
from hc.prompts.planner import build_planner_prompt

AGENT = AgentRef(id=AgentId("agt_cli"), name="Ada")
APP = AppRef(bundle_id="com.apple.Notes", pid=10, name="Notes")


@pytest.mark.parametrize(
    "line",
    ["bring_forward", "Bring_Forward", "BRING_FORWARD", '"bring_forward"', "bring_forward Notes",
     "bring_forward e1", " bring_forward"],
)  # fmt: skip
def test_planner_cannot_bring_forward(line: str) -> None:
    assert isinstance(parse_line(line, 1), ParseError)


def test_to_action_refuses_a_bring_forward_command() -> None:
    command = Command(Verb.BRING_FORWARD, 1, None, MappingProxyType({}), ())
    with pytest.raises(ValueError):
        to_action(command, agent=AGENT, app=APP, turn=TurnId("trn_1"))


def test_the_planner_prompt_never_names_it() -> None:
    table = ElementTable(gen=1, app_name="Notes", window_title=None, has_window=True, reach="ok",
                         capability="ax_rich")
    prompt = build_planner_prompt(task="tidy up", table=table, tag="0123456789ab", budget_tokens=4000)
    assert "bring_forward" not in prompt.system and "bring_forward" not in prompt.user
